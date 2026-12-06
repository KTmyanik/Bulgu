"""Metin çıkarma işçi süreçleri.

Bozuk bir belge bir kütüphaneyi kilitleyebilir ya da belleği tüketebilir. Bu yüzden her
çıkarma ayrı bir süreçte, zaman aşımıyla yapılır; süreyi aşan işçi öldürülüp yenisi başlatılır.
İşçiler düşük CPU/G/Ç önceliğiyle (Windows arka plan modu) çalışır.

Süre sınırı işlemci süresiyle ölçülür, saat süresiyle değil: pille çalışırken ya da makine
meşgulken Windows arka plan süreçlerine çok az işlemci verir; saat süresiyle ölçülseydi büyük
ama sağlam dosyalar "süre aşıldı" sayılırdı. Takılıp işlemci de harcamayan durumlar (ör. ağ
dosyasında bekleme) için ayrıca uzun bir saat sınırı vardır.
"""
from __future__ import annotations

import hashlib
import multiprocessing as mp
import time
from dataclasses import asdict, dataclass
from multiprocessing.connection import Connection, wait

from . import winapi
from .extract import base
from .extract.base import ExtractError, Limits


@dataclass
class Task:
    id: int
    path: str
    expected_hash: str | None  # aynıysa metin yeniden çıkarılmaz


@dataclass
class Result:
    id: int
    path: str
    hash: str | None = None
    unchanged: bool = False
    text: str | None = None
    truncated: bool = False
    reason: str | None = None  # başarısızlık nedeni (extract.base sabitleri)
    detail: str = ""


def file_hash(path: str) -> str:
    h = hashlib.blake2b(digest_size=16)
    with open(winapi.long_path(path), "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def clean_text(text: str) -> str:
    """UTF-8'e çevrilemeyen karakterleri (eşsiz vekil karakterler, ör. JSON'daki yarım
    "\\ud83d" kaçışı) ve NUL'u temizler. Çoğu metinde hiçbir şey değişmez."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", "replace").decode("utf-8")
    return text.replace("\x00", " ") if "\x00" in text else text


def run_task(task: Task, limits: Limits) -> Result:
    """Tek bir dosyayı işler. İşçi süreçte ve testlerde doğrudan kullanılır."""
    from .extract import registry

    res = Result(task.id, task.path)
    try:
        res.hash = file_hash(task.path)
        if task.expected_hash and res.hash == task.expected_hash:
            res.unchanged = True
            return res
        out = registry.extract(winapi.long_path(task.path), limits)
        res.text, res.truncated = clean_text(out.text), out.truncated
    except ExtractError as exc:
        res.reason, res.detail = exc.reason, exc.detail[:300]
    except FileNotFoundError:
        res.reason = base.GONE
    except PermissionError:
        res.reason = base.LOCKED
    except OSError as exc:
        # 32: başka bir süreç kullanıyor, 33: kilitli bölge
        res.reason = base.LOCKED if getattr(exc, "winerror", None) in (32, 33) else base.ERROR
        res.detail = str(exc)[:300]
    except MemoryError:
        res.reason = base.TOO_LARGE
    except Exception as exc:  # bir kütüphane hatası işçiyi düşürmesin
        res.reason, res.detail = base.ERROR, f"{type(exc).__name__}: {exc}"[:300]
    return res


def _worker_main(conn: Connection, limits: dict) -> None:
    winapi.enter_background_mode()
    lim = Limits(**limits)
    while True:
        try:
            task = conn.recv()
        except (EOFError, OSError):
            return
        if task is None:
            return
        conn.send(asdict(run_task(Task(**task), lim)))


class _Slot:
    def __init__(self, ctx, limits: dict, target=None) -> None:
        self.parent, child = ctx.Pipe()
        self.proc = ctx.Process(target=target or _worker_main, args=(child, limits), daemon=True)
        self.proc.start()
        child.close()
        self.task: Task | None = None
        self.started = 0.0
        self.cpu_start = 0.0

    def cpu(self) -> float | None:
        return winapi.process_cpu_seconds(self.proc.sentinel)

    def kill(self) -> None:
        try:
            self.proc.kill()
            self.proc.join(2)
        except Exception:
            pass
        self.parent.close()


class WorkerPool:
    def __init__(self, workers: int, limits: Limits, timeout_s: float,
                 hang_s: float | None = None, target=None) -> None:
        self._ctx = mp.get_context("spawn")
        self._target = target  # testler için: işçi süreç işlevi
        self._limits = asdict(limits)
        self._timeout = timeout_s  # işlemci süresi
        self._hang = hang_s if hang_s is not None else max(timeout_s * 5, 600)  # saat süresi
        self._slots = [
            _Slot(self._ctx, self._limits, self._target) for _ in range(max(1, workers))
        ]

    @property
    def free(self) -> int:
        return sum(1 for s in self._slots if s.task is None)

    @property
    def busy(self) -> int:
        return len(self._slots) - self.free

    def submit(self, task: Task) -> None:
        for slot in self._slots:
            if slot.task is None:
                slot.task, slot.started = task, time.monotonic()
                slot.cpu_start = slot.cpu() or 0.0
                slot.parent.send(asdict(task))
                return
        raise RuntimeError("boş işçi yok")

    def poll(self, timeout: float = 0.2) -> list[Result]:
        """Biten işlerin sonuçları. Süreyi aşan ya da çöken işçiler yeniden başlatılır."""
        results: list[Result] = []
        busy = {s.parent: s for s in self._slots if s.task is not None}
        if busy:
            for conn in wait(list(busy), timeout):
                slot = busy[conn]
                try:
                    results.append(Result(**conn.recv()))
                    slot.task = None
                except (EOFError, OSError):
                    results.append(self._restart(slot, base.ERROR, "işçi süreç kapandı"))
        now = time.monotonic()
        for slot in self._slots:
            if slot.task is None:
                continue
            wall = now - slot.started
            if wall <= self._timeout:
                continue  # işlemci süresi saat süresini geçemez: sormaya gerek yok
            cpu = slot.cpu()
            if cpu is None:  # ölçülemiyorsa (Windows dışı) saat süresi
                if wall > self._timeout:
                    results.append(self._restart(slot, base.TIMEOUT))
            elif cpu - slot.cpu_start > self._timeout:
                results.append(self._restart(slot, base.TIMEOUT, "işlemci süresi"))
            elif wall > self._hang:
                results.append(self._restart(slot, base.TIMEOUT, "yanıt vermedi"))
        return results

    def _restart(self, slot: _Slot, reason: str, detail: str = "") -> Result:
        task = slot.task
        slot.kill()
        i = self._slots.index(slot)
        self._slots[i] = _Slot(self._ctx, self._limits, self._target)
        return Result(task.id, task.path, reason=reason, detail=detail)

    def close(self) -> None:
        for slot in self._slots:
            try:
                if slot.task is None:
                    slot.parent.send(None)
                    slot.proc.join(1)
            except Exception:
                pass
            if slot.proc.is_alive():
                slot.kill()
            else:
                slot.parent.close()
