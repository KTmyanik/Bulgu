"""Arka plan indeksleme hizmeti: tek bir iş parçacığı, komut kuyruğu.

Arayüz komut gönderir (tam tarama, değişiklikler, yeniden oluştur, sil); hizmet sırayla
işler ve ilerlemeyi Qt sinyalleriyle bildirir. Veritabanına yalnızca bu iş parçacığı yazar.
"""
from __future__ import annotations

import logging
import queue
import threading
import time

from PySide6.QtCore import QObject, Signal

from . import config, paths
from .index import db
from .index import repository as repo
from .indexer import Indexer, Progress, Summary

log = logging.getLogger(__name__)

RESCAN_HOURS = 6  # izleme olay kaçırabilir; düzenli uzlaştırma taraması


class IndexService(QObject):
    progress = Signal(object)  # Progress
    finished = Signal(object)  # Summary
    cleared = Signal()  # indeks silindi; arayüz sonuçları temizlemeli

    def __init__(self) -> None:
        super().__init__()
        self._queue: queue.Queue = queue.Queue()
        self._stop = threading.Event()  # uygulama kapanıyor
        self._abort = threading.Event()  # şu anki işi bırak (yeniden oluştur/sil için)
        self.user_paused = threading.Event()
        self.busy = False
        self._last_full = 0.0
        self._thread = threading.Thread(target=self._run, name="bulgu-indexer", daemon=True)

    # ---- arayüzden çağrılır -------------------------------------------------------------
    def start(self) -> None:
        self._thread.start()

    def full_scan(self, force_network: bool = False) -> None:
        """`force_network`: kullanıcı başlattı (ağ klasörleri de taranır, pil beklenmez)."""
        self._queue.put(("full", force_network))

    def changes(self, items: list[tuple[str, str, str | None]]) -> None:
        self._queue.put(("changes", items))

    def rebuild(self) -> None:
        self._abort.set()
        self._queue.put(("rebuild", None))

    def wipe(self) -> None:
        """Tüm indeksi siler ve indekslemeyi duraklatır (kullanıcı "Sürdür" diyene kadar)."""
        self._abort.set()
        self.user_paused.set()
        self._queue.put(("wipe", None))

    def reload_settings(self) -> None:
        self._queue.put(("settings", None))

    def set_paused(self, paused: bool) -> None:
        (self.user_paused.set if paused else self.user_paused.clear)()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._abort.set()
        self._queue.put(("quit", None))
        self._thread.join(timeout)

    # ---- iş parçacığı -------------------------------------------------------------------
    def _run(self) -> None:
        ix = Indexer(paths.db_path(), progress=self._on_progress)
        ix.pause = self.user_paused  # duraklatma bayrağı paylaşılır
        try:
            while not self._stop.is_set():
                try:
                    cmd, arg = self._queue.get(timeout=60)
                except queue.Empty:
                    if time.monotonic() - self._last_full > RESCAN_HOURS * 3600:
                        self._queue.put(("full", False))
                    continue
                if cmd == "quit":
                    break
                try:
                    ix = self._handle(ix, cmd, arg)
                except Exception:  # hizmet düşmesin; hata günlüğe
                    log.exception("indeksleme komutu başarısız: %s", cmd)
                    self.busy = False
                    self.finished.emit(Summary())
        finally:
            ix.close()

    def _handle(self, ix: Indexer, cmd: str, arg) -> Indexer:
        if cmd in ("rebuild", "wipe"):
            self._abort.clear()
            self._drain()
            repo.clear_index(ix.conn)
            if cmd == "wipe":
                repo.clear_history(ix.conn)
                ix.conn.execute("VACUUM")
                self.cleared.emit()
                self.finished.emit(Summary())
                return ix
            cmd, arg = "full", False
        if cmd == "settings":
            ix.close()
            ix = Indexer(paths.db_path(), progress=self._on_progress)
            ix.pause = self.user_paused
            return ix
        self.busy = True
        if cmd == "full":
            self._last_full = time.monotonic()
            # Kuyruktaki fazladan tam taramalar birleştirilir.
            force = arg or self._drain_kind("full")
            summary = ix.run_full(self._abort_or_stop(), force_network=force, manual=force)
        else:  # changes
            items = list(arg) + self._drain_kind("changes", collect=True)
            summary = ix.process_changes(items, self._abort_or_stop())
        self._abort.clear()
        self.busy = False
        self.finished.emit(summary)
        return ix

    def _abort_or_stop(self) -> threading.Event:
        """Uygulama kapanırken ya da yeniden oluşturma istenince işi kesen olay."""
        ev = threading.Event()

        def watch() -> None:
            while not ev.is_set():
                if self._stop.is_set() or self._abort.is_set():
                    ev.set()
                    return
                time.sleep(0.2)
                if not self.busy:
                    return

        threading.Thread(target=watch, daemon=True).start()
        return ev

    def _drain(self) -> None:
        """Bekleyen komutları atar (yeniden oluşturma/silme öncesi)."""
        rest = []
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item[0] in ("quit", "settings", "wipe", "rebuild"):
                rest.append(item)
        for item in rest:
            self._queue.put(item)

    def _drain_kind(self, kind: str, collect: bool = False):
        keep, got = [], []
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            (got if item[0] == kind else keep).append(item)
        for item in keep:
            self._queue.put(item)
        if collect:
            return [c for _, items in got for c in items]
        return any(arg for _, arg in got)

    def _on_progress(self, p: Progress) -> None:
        self.progress.emit(p)


def open_reader():
    """Arayüz iş parçacığı için ayrı bir okuma bağlantısı (WAL: yazmayla eşzamanlı okur)."""
    return db.connect(paths.db_path())


def first_run_setup(conn) -> bool:
    """İlk açılış: Belgeler/Masaüstü/İndirilenler ve varsayılan hariç tutma kuralları."""
    settings = config.load(conn)
    if settings.first_run_done:
        return False
    if not repo.list_roots(conn):
        for root in paths.default_roots():
            repo.add_root(conn, root)
    if not repo.list_excludes(conn):
        repo.set_excludes(conn, config.DEFAULT_EXCLUDES)
    settings.first_run_done = True
    config.save(conn, settings)
    return True
