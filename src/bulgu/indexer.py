"""İndeksleme: tara → karşılaştır → çıkar → yaz → temizle (docs/MIMARI.md §7).

Bir `Indexer` tek bir iş parçacığında kullanılır: veritabanına yalnızca o yazar. İşçi
süreçler yalnızca metin çıkarır. Arayüz ilerlemeyi `progress` geri çağrısıyla alır.
"""
from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

from . import config, paths, winapi
from .extract import base
from .extract.base import Limits
from .index import db
from .index import repository as repo
from .scanner import Entry, Excluder, entry_for, scan
from .workers import Result, Task, WorkerPool

log = logging.getLogger(__name__)

BATCH = 500  # bu kadar sonuçta bir commit (az commit = az FTS parçası, hızlı yazma)
FLUSH_S = 3.0


@dataclass
class Progress:
    phase: str  # tarama | indeksleme | temizlik | duraklatildi | bitti
    root: str = ""
    done: int = 0
    total: int = 0
    current: str = ""
    message: str = ""


@dataclass
class Summary:
    scanned: int = 0
    indexed: int = 0
    unchanged: int = 0
    moved: int = 0
    deleted: int = 0
    failed: int = 0
    skipped: int = 0
    roots_unavailable: list[str] = field(default_factory=list)
    stopped: bool = False
    seconds: float = 0.0


class Indexer:
    def __init__(
        self,
        db_path,
        settings: config.Settings | None = None,
        progress: Callable[[Progress], None] | None = None,
    ) -> None:
        self.conn = db.connect(db_path)
        self.settings = settings or config.load(self.conn)
        self._progress = progress or (lambda p: None)
        self.pause = threading.Event()  # set: kullanıcı duraklattı
        self._pool: WorkerPool | None = None
        self._summary = Summary()
        self._last_pause_check = 0.0
        self.manual = False  # kullanıcı "Şimdi tara" dedi: pil ve tam ekran koşulları atlanır
        self.conn.execute("PRAGMA cache_size = -65536")  # 64 MB: büyük indekste yazma hızı

    # ---- yardımcılar --------------------------------------------------------------------
    @property
    def limits(self) -> Limits:
        s = self.settings
        return Limits(
            max_text_bytes=s.max_text_mb * 1024 * 1024,
            max_chars=s.max_chars,
            xlsx_max_cells=s.xlsx_max_cells,
        )

    def _pool_get(self) -> WorkerPool:
        if self._pool is None:
            self._pool = WorkerPool(self.settings.workers, self.limits, self.settings.timeout_s)
        return self._pool

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None
        self.conn.close()

    def _excluder(self, roots: list[repo.Root], current: repo.Root) -> Excluder:
        others = [
            r.path for r in roots
            if r.id != current.id and _is_under(r.path, current.path)
        ]
        return Excluder(repo.list_excludes(self.conn), skip_dirs=others)

    def auto_pause_reason(self) -> str | None:
        s = self.settings
        if self.pause.is_set():
            return "Duraklatıldı"
        if not self.manual and s.pause_on_battery and winapi.battery_low():
            return "Pil az ya da pil tasarrufu açık"
        if not self.manual and s.pause_on_fullscreen and winapi.user_busy():
            return "Tam ekran uygulama ya da sunum açık"
        try:
            free = shutil.disk_usage(paths.app_dir()).free
        except OSError:
            free = None
        if free is not None and free < s.min_free_gb * 1024**3:
            return f"Diskte {s.min_free_gb:g} GB'tan az boş alan var"
        return None

    def _wait_if_paused(self, stop: threading.Event) -> None:
        """Duraklatma koşullarını en fazla 2 sn'de bir sorar (pil/disk sorguları ucuz değil)."""
        while not stop.is_set():
            now = time.monotonic()
            if now - self._last_pause_check < 2 and not self.pause.is_set():
                return
            self._last_pause_check = now
            reason = self.auto_pause_reason()
            if reason is None:
                return
            self._progress(Progress("duraklatildi", message=reason))
            self._last_pause_check = 0.0  # sürdürülünce hemen yeniden sor
            stop.wait(3)

    # ---- tam tarama ---------------------------------------------------------------------
    def run_full(self, stop: threading.Event | None = None, force_network: bool = False,
                 manual: bool = False) -> Summary:
        """Bütün kökleri eşitler. `manual`: kullanıcı başlattı, pil ve tam ekran beklenmez."""
        self.manual = manual
        try:
            return self._run_full(stop, force_network)
        finally:
            self.manual = False

    def _run_full(self, stop: threading.Event | None, force_network: bool) -> Summary:
        stop = stop or threading.Event()
        started = time.monotonic()
        self._summary = Summary()
        roots = repo.list_roots(self.conn, enabled_only=True)
        for root in roots:
            if stop.is_set():
                break
            if not os.path.isdir(winapi.long_path(root.path)):
                # USB disk takılı değil, ağ paylaşımına erişilemiyor: kayıtlar silinmez.
                self._summary.roots_unavailable.append(root.path)
                continue
            if winapi.is_network_path(root.path) and not force_network and root.last_scan:
                last = datetime.fromisoformat(root.last_scan)
                if datetime.now() - last < timedelta(hours=self.settings.network_scan_hours):
                    continue
            stamp = repo.now_iso()
            completed = self._sync(root, root.path, self._excluder(roots, root), stop,
                                   retry_locked=True)
            if completed:
                repo.mark_root_scanned(self.conn, root.id, stamp)
        self._summary.stopped = stop.is_set()
        self._summary.seconds = time.monotonic() - started
        self._progress(Progress("bitti", message=_summary_text(self._summary)))
        return self._summary

    # ---- izleme olayları ----------------------------------------------------------------
    def process_changes(
        self, changes: list[tuple[str, str, str | None]], stop: threading.Event | None = None
    ) -> Summary:
        """İzleme olayları: (tür, yol, hedef). tür: created | modified | deleted | moved."""
        stop = stop or threading.Event()
        self._summary = Summary()
        roots = repo.list_roots(self.conn, enabled_only=True)
        for kind, src, dest in changes:
            if stop.is_set():
                break
            if kind == "moved" and dest:
                self._handle_move(roots, src, dest, stop)
                continue
            if kind == "deleted":
                if not os.path.exists(winapi.long_path(src)):
                    with self.conn:
                        self._summary.deleted += repo.delete_path(self.conn, src)
                continue
            self._sync_path(roots, src, stop)
        return self._summary

    def _sync_path(self, roots: list[repo.Root], path: str, stop: threading.Event) -> None:
        root = _root_of(roots, path)
        if root is None:
            return
        if os.path.isdir(winapi.long_path(path)):
            self._sync(root, path, self._excluder(roots, root), stop)
        elif os.path.exists(winapi.long_path(path)):
            self._sync(root, path, self._excluder(roots, root), stop, single_file=True)
        else:
            with self.conn:
                self._summary.deleted += repo.delete_path(self.conn, path)

    def _handle_move(self, roots, src: str, dest: str, stop: threading.Event) -> None:
        old = repo.get_file(self.conn, src)
        if old is not None:
            e = entry_for(dest, None)
            root = _root_of(roots, dest)
            if e and root and (e.size, e.mtime_ns) == (old.size, old.mtime_ns):
                with self.conn:
                    repo.move_file(self.conn, old.id, root_id=root.id, path=e.path, name=e.name,
                                   ext=e.ext, seen_at=repo.now_iso())
                self._summary.moved += 1
                return
        elif os.path.isdir(winapi.long_path(dest)):
            # Klasör taşındı: içindeki kayıtların yalnızca yolu değişir, metin aynı kalır.
            root = _root_of(roots, dest)
            if root is not None:
                with self.conn:
                    self.conn.execute(
                        "UPDATE files SET path = ? || substr(path, ?), root_id = ? "
                        "WHERE path LIKE ? ESCAPE '!'",
                        (dest, len(src) + 1, root.id, _like_prefix(src)),
                    )
        with self.conn:
            self._summary.deleted += repo.delete_path(self.conn, src)
        self._sync_path(roots, dest, stop)

    # ---- çekirdek ------------------------------------------------------------------------
    def _sync(
        self,
        root: repo.Root,
        base_path: str,
        excluder: Excluder,
        stop: threading.Event,
        *,
        single_file: bool = False,
        retry_locked: bool = False,
    ) -> bool:
        """`base_path` altını veritabanıyla eşitler. Yarıda kesilmediyse True."""
        s = self._summary
        self._wait_if_paused(stop)
        if stop.is_set():
            return False
        self._progress(Progress("tarama", root=root.path, current=base_path))

        # 1) tara
        if single_file:
            e = entry_for(base_path, excluder, root.path)
            entries = [e] if e else []
            known = {}
            old = repo.get_file(self.conn, base_path)
            if old:
                known[old.path.lower()] = old
        else:
            entries = []
            last = time.monotonic()
            for e in scan(base_path, excluder, stop,
                          on_error=lambda p, exc: log.info("erişilemedi: %s (%s)", p, exc)):
                entries.append(e)
                if time.monotonic() - last > 0.5:
                    last = time.monotonic()
                    self._progress(Progress("tarama", root=root.path, done=len(entries),
                                            current=e.path))
            if stop.is_set():
                return False
            if os.path.normcase(base_path) == os.path.normcase(root.path):
                known = repo.files_of_root(self.conn, root.id)
            else:
                known = {
                    r.path.lower(): r for r in (
                        repo._file(row) for row in self.conn.execute(
                            f"SELECT {repo._FILE_COLS} FROM files WHERE path LIKE ? ESCAPE '!'",
                            (_like_prefix(base_path),),
                        )
                    )
                }
        s.scanned += len(entries)

        # 2) karşılaştır
        seen: set[str] = set()
        new: list[Entry] = []
        changed: list[tuple[Entry, repo.FileRow]] = []
        for e in entries:
            key = e.path.lower()
            seen.add(key)
            old = known.get(key)
            if old is None:
                new.append(e)
            elif old.status == repo.PENDING:
                changed.append((e, old))
            elif (e.size, e.mtime_ns) != (old.size, old.mtime_ns):
                changed.append((e, old))
            elif e.cloud_only != (old.reason == base.CLOUD_ONLY):
                changed.append((e, old))  # OneDrive'dan indirildi ya da buluta alındı
            elif retry_locked and old.reason == base.LOCKED:
                changed.append((e, old))
            else:
                s.unchanged += 1
        missing = {k: r for k, r in known.items() if k not in seen}

        # Taşınan/yeniden adlandırılan dosyalar: ad + boyut + tarih aynıysa metin yeniden
        # çıkarılmaz. Ad değiştiyse boyut + tarih + uzantı, tek aday olduğunda yeterli.
        if missing and new:
            by_sig: dict[tuple, list[repo.FileRow]] = {}
            for r in missing.values():
                if r.status in (repo.INDEXED, repo.PARTIAL):
                    by_sig.setdefault((r.size, r.mtime_ns, r.ext), []).append(r)
            still_new = []
            with self.conn:
                for e in new:
                    cands = by_sig.get((e.size, e.mtime_ns, e.ext), [])
                    pick = next((c for c in cands if c.name.lower() == e.name.lower()), None)
                    if pick is None and len(cands) == 1:
                        pick = cands[0]
                    if pick is not None and not e.cloud_only:
                        cands.remove(pick)
                        missing.pop(pick.path.lower(), None)
                        repo.move_file(self.conn, pick.id, root_id=root.id, path=e.path,
                                       name=e.name, ext=e.ext, seen_at=repo.now_iso())
                        s.moved += 1
                    else:
                        still_new.append(e)
            new = still_new

        # Yeni dosyalar hemen "bekliyor" olarak eklenir: adlarıyla hemen aranabilirler ve
        # uygulama kapanırsa bir sonraki açılışta kaldıkları yerden devam edilir.
        work: list[tuple[Entry, str | None]] = []
        retry: set[str] = set()  # daha önce okunamamış dosyalar: en sona
        with self.conn:
            for e in new:
                if self._handle_without_extraction(root, e):
                    continue
                repo.upsert_file(self.conn, root_id=root.id, path=e.path, name=e.name,
                                 ext=e.ext, size=e.size, mtime_ns=e.mtime_ns,
                                 status=repo.PENDING)
                work.append((e, None))
            for e, old in changed:
                if self._handle_without_extraction(root, e):
                    continue
                expected = old.hash if old.status in (repo.INDEXED, repo.PARTIAL) else None
                work.append((e, expected))
                if old.status == repo.FAILED:
                    retry.add(e.path)

        # Ucuz dosyalar önce: dosyaların çoğu birkaç dakikada aranabilir olur, ağır PDF'ler ve
        # daha önce okunamamış dosyalar sona kalır.
        work.sort(key=lambda w: (w[0].path in retry, _cost(w[0])))

        # 3) çıkar + 4) yaz
        if work and not self._extract_all(root, work, stop):
            return False

        # 5) temizle: silinen dosyalar
        if missing and not stop.is_set():
            self._progress(Progress("temizlik", root=root.path, total=len(missing)))
            with self.conn:
                s.deleted += repo.delete_files(self.conn, [r.id for r in missing.values()])
        return not stop.is_set()

    def _handle_without_extraction(self, root: repo.Root, e: Entry) -> bool:
        """Bulutta duran ya da çok büyük dosyalar yalnızca adlarıyla indekslenir."""
        reason = None
        if e.cloud_only:
            reason = base.CLOUD_ONLY
        elif e.size > self.settings.max_file_mb * 1024 * 1024:
            reason = base.TOO_LARGE
        if reason is None:
            return False
        repo.upsert_file(self.conn, root_id=root.id, path=e.path, name=e.name, ext=e.ext,
                         size=e.size, mtime_ns=e.mtime_ns, status=repo.SKIPPED, reason=reason)
        self._summary.skipped += 1
        return True

    def _extract_all(self, root: repo.Root, work: list[tuple[Entry, str | None]],
                     stop: threading.Event) -> bool:
        pool = self._pool_get()
        entries = {i: e for i, (e, _) in enumerate(work)}
        queue = list(enumerate(work))
        queue.reverse()  # pop() ile sırayla
        pending: list[Result] = []
        done, total = 0, len(work)
        last_flush = time.monotonic()
        last_report = 0.0
        while (queue or pool.busy) and not stop.is_set():
            if queue and pool.free:
                self._wait_if_paused(stop)
                if stop.is_set():
                    break
            while queue and pool.free:
                i, (e, expected) = queue.pop()
                pool.submit(Task(i, e.path, expected))
            for res in pool.poll(0.2):
                pending.append(res)
                done += 1
            now = time.monotonic()
            if len(pending) >= BATCH or (pending and now - last_flush > FLUSH_S):
                self._write(root, entries, pending)
                pending.clear()
                last_flush = now
            if now - last_report > 0.3:
                last_report = now
                cur = entries[queue[-1][0]].path if queue else ""
                self._progress(Progress("indeksleme", root=root.path, done=done, total=total,
                                        current=cur))
        if stop.is_set():
            # Yarıda kalan işler: işçiler kapatılınca sonuçları beklenmez.
            if self._pool is not None:
                self._pool.close()
                self._pool = None
        if pending:
            self._write(root, entries, pending)
        self._progress(Progress("indeksleme", root=root.path, done=done, total=total))
        return not stop.is_set()

    def _write(self, root: repo.Root, entries: dict[int, Entry], results: list[Result]) -> None:
        with self.conn:
            for res in results:
                e = entries[res.id]
                # Her dosya kendi kayıt noktasında: beklenmeyen bir hata yalnızca o dosyayı
                # etkiler, taramanın tamamını düşürmez.
                self.conn.execute("SAVEPOINT dosya")
                try:
                    self._write_one(root, e, res)
                    self.conn.execute("RELEASE dosya")
                except Exception:
                    self.conn.execute("ROLLBACK TO dosya")
                    self.conn.execute("RELEASE dosya")
                    log.exception("yazılamadı: %s", e.path)
                    try:
                        repo.upsert_file(
                            self.conn, root_id=root.id, path=e.path, name=e.name, ext=e.ext,
                            size=e.size, mtime_ns=e.mtime_ns, hash=res.hash,
                            status=repo.FAILED, reason=base.ERROR,
                        )
                    except Exception:
                        log.exception("hata kaydı da yazılamadı: %s", e.path)
                    self._summary.failed += 1

    def _write_one(self, root: repo.Root, e: Entry, res: Result) -> None:
        s = self._summary
        common = dict(root_id=root.id, path=e.path, name=e.name, ext=e.ext,
                      size=e.size, mtime_ns=e.mtime_ns, hash=res.hash)
        if res.unchanged:
            row = repo.get_file(self.conn, e.path)
            if row:
                repo.update_mtime(self.conn, row.id, e.size, e.mtime_ns, repo.now_iso())
            s.unchanged += 1
        elif res.reason == base.GONE:
            repo.delete_path(self.conn, e.path)
            s.deleted += 1
        elif res.reason:
            status = repo.SKIPPED if res.reason == base.TOO_LARGE else repo.FAILED
            repo.upsert_file(self.conn, status=status, reason=res.reason, **common)
            s.failed += 1
            log.info("okunamadı: %s (%s %s)", e.path, res.reason, res.detail)
        else:
            status = repo.PARTIAL if res.truncated else repo.INDEXED
            reason = base.TRUNCATED if res.truncated else None
            repo.upsert_file(self.conn, status=status, reason=reason, text=res.text,
                             **common)
            s.indexed += 1


# Bayt başına göreli okuma maliyeti (ölçüm: PDF düz metinden kat kat yavaş).
_COST_WEIGHT = {"pdf": 20, "xlsx": 5, "xlsm": 5, "docx": 3}


def _cost(e: Entry) -> int:
    return e.size * _COST_WEIGHT.get(e.ext, 1)


def _is_under(child: str, parent: str) -> bool:
    c, p = os.path.normcase(child.rstrip("\\/")), os.path.normcase(parent.rstrip("\\/"))
    return c != p and c.startswith(p + "\\")


def _root_of(roots: list[repo.Root], path: str) -> repo.Root | None:
    """Yolu içeren en özel (en uzun) kök."""
    best = None
    for r in roots:
        if _is_under(path, r.path) or os.path.normcase(path) == os.path.normcase(r.path):
            if best is None or len(r.path) > len(best.path):
                best = r
    return best


def _like_prefix(folder: str) -> str:
    prefix = folder.rstrip("\\/") + "\\"
    return prefix.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def _summary_text(s: Summary) -> str:
    parts = [f"{s.indexed} dosya indekslendi"]
    if s.moved:
        parts.append(f"{s.moved} taşındı")
    if s.deleted:
        parts.append(f"{s.deleted} silindi")
    if s.failed:
        parts.append(f"{s.failed} okunamadı")
    if s.roots_unavailable:
        parts.append(f"{len(s.roots_unavailable)} klasöre erişilemedi")
    if s.stopped:
        parts.append("durduruldu")
    return ", ".join(parts)
