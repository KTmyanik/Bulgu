"""Klasör izleme (watchdog / ReadDirectoryChangesW).

Olaylar hemen işlenmez: 2 saniye sessizlik olunca toplu olarak indeksleyiciye gider. Aynı
dosyaya art arda gelen olaylar (Office kaydederken birkaç kez yazar) tek bir işe dönüşür.
Ağ paylaşımları izlenmez; onlar periyodik taranır. İzleme olay kaçırabilir (tampon taşması,
uyku), bu yüzden hizmet düzenli aralıklarla tam tarama da yapar.
"""
from __future__ import annotations

import logging
import os
import threading
import time

from . import paths, winapi
from .extract.registry import is_supported

log = logging.getLogger(__name__)

QUIET_S = 2.0


class Watcher:
    def __init__(self) -> None:
        self._observer = None
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[str, str, str | None]] = {}
        self._last_event = 0.0
        self._ignore = os.path.normcase(str(paths.app_dir()))
        self.overflowed = False  # olay kaybı şüphesi: tam tarama gerekir

    def start(self, roots: list[str]) -> list[str]:
        """Yerel kökleri izlemeye başlar; izlenemeyen kökleri döner."""
        self.stop()
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError:
            return roots
        watcher = self

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event):  # noqa: N802
                watcher._on_event(event)

        self._observer = Observer()
        failed = []
        for root in roots:
            if winapi.is_network_path(root) or not os.path.isdir(root):
                failed.append(root)
                continue
            try:
                self._observer.schedule(Handler(), root, recursive=True)
            except OSError as exc:
                log.warning("izlenemiyor: %s (%s)", root, exc)
                failed.append(root)
        self._observer.daemon = True
        self._observer.start()
        return failed

    def stop(self) -> None:
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(3)
            except Exception:
                pass
            self._observer = None

    def _on_event(self, event) -> None:
        kind = event.event_type  # created | modified | deleted | moved | closed | opened
        if kind not in ("created", "modified", "deleted", "moved"):
            return
        src = os.fsdecode(event.src_path)
        dest = os.fsdecode(getattr(event, "dest_path", "") or "") or None
        if os.path.normcase(src).startswith(self._ignore):
            return  # kendi veritabanımız
        if not event.is_directory:
            relevant = is_supported(src) or (dest is not None and is_supported(dest))
            if not relevant:
                return
        elif kind == "modified":
            return  # klasör "değişti": içindeki dosyaların kendi olayları gelir
        with self._lock:
            if kind == "moved":
                self._pending.pop(src, None)
                self._pending[dest or src] = (kind, src, dest)
            else:
                prev = self._pending.get(src)
                if prev and prev[0] == "moved":
                    pass  # taşıma kaydı korunur; ardından gelen "modified" onu ezmesin
                else:
                    self._pending[src] = (kind, src, None)
            self._last_event = time.monotonic()

    def take_ready(self) -> list[tuple[str, str, str | None]]:
        """Son olaydan bu yana yeterince sessiz kalındıysa bekleyen değişiklikler."""
        with self._lock:
            if not self._pending or time.monotonic() - self._last_event < QUIET_S:
                return []
            items = list(self._pending.values())
            self._pending.clear()
        # Silmeler önce: aynı yola yeniden oluşturulan dosya doğru işlensin.
        order = {"deleted": 0, "moved": 1, "created": 2, "modified": 3}
        items.sort(key=lambda i: order.get(i[0], 9))
        return items
