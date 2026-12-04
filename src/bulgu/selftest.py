"""Paket doğrulaması: `Bulgu.exe --self-test rapor.txt`

Çalışan kopyaya ve gerçek indekse dokunmaz: geçici bir klasörde örnek belgeler üretir,
işçi süreçlerle indeksler, arar ve sonucu rapora yazar. Son satır "SONUÇ: başarılı" olmalıdır.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

from . import APP_NAME, __version__


def run(report: str | None) -> int:
    lines: list[str] = [f"{APP_NAME} {__version__} kendi testi · {time.strftime('%Y-%m-%d %H:%M')}",
                        f"Python {sys.version.split()[0]} · SQLite {sqlite3.sqlite_version} · "
                        f"paketli: {bool(getattr(sys, 'frozen', False))}"]
    ok = True
    work = Path(tempfile.mkdtemp(prefix="bulgu-selftest-"))
    old_home = os.environ.get("BULGU_HOME")
    os.environ["BULGU_HOME"] = str(work / "home")

    def check(name: str, fn) -> None:
        nonlocal ok
        t = time.perf_counter()
        try:
            detail = fn() or ""
            lines.append(f"[TAMAM] {name} ({(time.perf_counter() - t) * 1000:.0f} ms) {detail}")
        except Exception as exc:  # rapor her durumda yazılsın
            ok = False
            lines.append(f"[HATA]  {name}: {type(exc).__name__}: {exc}")
            lines.extend("        " + l for l in traceback.format_exc().splitlines()[-6:])

    try:
        from . import samples

        files: dict = {}

        def fts():
            from .index import db

            db.check_fts_support()
            return "FTS5 trigram + contentless_delete"

        def make():
            files.update(samples.write_set(work / "belgeler"))
            return f"{len(files)} örnek dosya"

        def extract_in_workers():
            from .extract.base import Limits
            from .workers import Task, WorkerPool

            pool = WorkerPool(2, Limits(), timeout_s=60)
            try:
                tasks = list(files.values())
                results, queue = [], list(enumerate(tasks))
                end = time.time() + 120
                while (queue or pool.busy) and time.time() < end:
                    while queue and pool.free:
                        i, p = queue.pop()
                        pool.submit(Task(i, str(p), None))
                    results += pool.poll(0.2)
            finally:
                pool.close()
            bad = [f"{Path(r.path).suffix}: {r.reason} {r.detail}" for r in results if r.reason]
            if bad or len(results) != len(tasks):
                raise RuntimeError(f"{len(results)}/{len(tasks)} sonuç; sorunlar: {bad}")
            return "pdf, docx, xlsx, json, xml, txt, sql, csv işçi süreçlerde okundu"

        def index_and_search():
            from . import config, paths
            from .index import db
            from .index import repository as repo
            from .indexer import Indexer
            from .search import search

            conn = db.connect(paths.db_path())
            repo.add_root(conn, str(work / "belgeler"))
            s = config.load(conn)
            s.pause_on_battery = s.pause_on_fullscreen = False
            s.min_free_gb = 0
            ix = Indexer(paths.db_path(), s)
            try:
                summary = ix.run_full(threading.Event())
            finally:
                ix.close()
            expected = {
                "IŞIK": "notlar.txt", "isik": "notlar.txt", "kredilimit": "prosedur.sql",
                '"kredi riski"': "Kredi Risk Raporu.docx", "personel": "Bütçe 2026.xlsx",
                "fesih": "sozlesme.pdf", "rapor-db": "ayarlar.json", "çeyrek": "rapor.xml",
            }
            wrong = []
            for q, name in expected.items():
                got = [h.name for h in search(conn, q).hits]
                if got != [name]:
                    wrong.append(f"{q} → {got}")
            conn.close()
            if wrong:
                raise RuntimeError("; ".join(wrong))
            return f"{summary.indexed} dosya indekslendi, {len(expected)} arama doğru"

        def gui():
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            from PySide6.QtWidgets import QApplication

            from .ui.icons import app_icon

            app = QApplication.instance() or QApplication([])
            if app_icon().pixmap(32, 32).isNull():
                raise RuntimeError("ikon çizilemedi")
            return "Qt arayüz bileşenleri yüklendi"

        check("Veritabanı", fts)
        check("Örnek belgeler", make)
        check("Metin çıkarma (işçi süreçler)", extract_in_workers)
        check("İndeksleme ve Türkçe arama", index_and_search)
        check("Arayüz", gui)
    finally:
        if old_home is None:
            os.environ.pop("BULGU_HOME", None)
        else:
            os.environ["BULGU_HOME"] = old_home
        shutil.rmtree(work, ignore_errors=True)

    lines.append(f"SONUÇ: {'başarılı' if ok else 'BAŞARISIZ'}")
    text = "\n".join(lines) + "\n"
    if report:
        Path(report).write_text(text, encoding="utf-8")
    elif sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except AttributeError:
            pass
        sys.stdout.write(text)
    return 0 if ok else 1
