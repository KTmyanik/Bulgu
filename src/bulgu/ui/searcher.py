"""Aramayı arayüz iş parçacığının dışında çalıştırır.

Büyük indekste yaygın bir sözcüğün araması yüzlerce milisaniye sürebilir; bu sırada yazmak
takılmasın diye arama kendi SQLite bağlantısıyla ayrı bir iş parçacığında çalışır. Yalnızca
en son istek işlenir; araya giren eski istekler atılır.
"""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Signal

from .. import paths
from ..index import db
from ..search import Response, search

log = logging.getLogger(__name__)


class Searcher(QObject):
    done = Signal(int, object)  # istek no, Response

    def __init__(self) -> None:
        super().__init__()
        self._cond = threading.Condition()
        self._request: tuple[int, str, set[str] | None] | None = None
        self._closed = False
        self._thread = threading.Thread(target=self._run, name="bulgu-search", daemon=True)
        self._thread.start()

    def request(self, seq: int, text: str, exts: set[str] | None) -> None:
        with self._cond:
            self._request = (seq, text, exts)
            self._cond.notify()

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify()
        self._thread.join(2)

    def _run(self) -> None:
        conn = db.connect(paths.db_path())
        try:
            while True:
                with self._cond:
                    while self._request is None and not self._closed:
                        self._cond.wait()
                    if self._closed:
                        return
                    seq, text, exts = self._request
                    self._request = None
                try:
                    res = search(conn, text, limit=100, exts=exts, snippets_for=40)
                except Exception as exc:  # arama iş parçacığı düşmesin
                    log.exception("arama başarısız")
                    res = Response([], None, error=f"Arama başarısız: {exc}")
                self.done.emit(seq, res)
        finally:
            conn.close()
