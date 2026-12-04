"""Arayüz duman testleri (ekransız: QT_QPA_PLATFORM=offscreen)."""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bulgu import config, paths, samples
from bulgu.index import db
from bulgu.index import repository as repo
from bulgu.indexer import Indexer


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _wait(qapp, cond, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def indexed(tmp_path):
    root = tmp_path / "belgeler"
    samples.write_set(root)
    conn = db.connect(paths.db_path())
    repo.add_root(conn, str(root))
    s = config.load(conn)
    s.pause_on_battery = s.pause_on_fullscreen = False
    s.min_free_gb = 0
    config.save(conn, s)
    ix = Indexer(paths.db_path(), s)
    ix.run_full()
    ix.close()
    yield conn, root
    conn.close()


def test_search_window(qapp, indexed):
    from bulgu.ui.search_window import SearchWindow

    conn, root = indexed
    w = SearchWindow(conn)
    w.present()
    # QTest.keyClicks ASCII dışı karakterlerde çöküyor; klavye ASCII ile, Türkçe metin setText ile.
    QTest.keyClicks(w.box, "isik")
    assert _wait(qapp, lambda: w.list.count() == 1)
    w.box.setText("IŞIK")
    assert _wait(qapp, lambda: "IŞIK" in w.list.itemWidget(w.list.item(0)).text())
    label = w.list.itemWidget(w.list.item(0)).text()
    assert "notlar.txt" in label and "IŞIK" in label and "background" in label
    w.box.setText("Akdeniz")
    assert _wait(qapp, lambda: w.list.count() == 2)
    w._filter_group.button(2).click()  # Word
    assert _wait(qapp, lambda: w.list.count() == 1)
    assert "Kredi Risk Raporu.docx" in w.list.itemWidget(w.list.item(0)).text()
    w._copy_path()
    assert QApplication.clipboard().text().endswith("Kredi Risk Raporu.docx")
    w._remember()
    assert repo.history(conn) == ["Akdeniz"]
    w.box.setText("TL")
    assert _wait(qapp, lambda: "3 karakter" in w.message.text())
    w.close_searcher()


def test_enter_opens_ctrl_enter_shows_folder(qapp, indexed, monkeypatch):
    from bulgu.ui import search_window as sw

    conn, root = indexed
    calls = []
    monkeypatch.setattr(sw.os, "startfile", lambda p: calls.append("open"), raising=False)
    monkeypatch.setattr(sw.winapi, "show_in_explorer", lambda p: calls.append("folder"))
    w = sw.SearchWindow(conn)
    w.present()
    w.box.setText("fesih")  # Enter, gecikmeli aramayı beklemeden çalıştırmalı
    QTest.keyClick(w.box, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert _wait(qapp, lambda: calls == ["folder"])
    QTest.keyClick(w.box, Qt.Key.Key_Return)
    assert _wait(qapp, lambda: calls == ["folder", "open"])
    w.close_searcher()


def test_settings_dialog_saves(qapp, indexed, tmp_path):
    from bulgu.ui.settings_dialog import SettingsDialog

    conn, root = indexed
    d = SettingsDialog(conn)
    d.excludes.setPlainText("node_modules\n*.bak")
    d.workers.setValue(1)
    d.autostart.setChecked(False)
    d.hotkey.setText("Ctrl+Alt+Space")
    d._save()
    assert d.excludes_changed
    assert repo.list_excludes(conn) == ["*.bak", "node_modules"]
    assert config.load(conn).workers == 1
    d.hotkey.setText("Ctrl+Bilinmeyen")
    d.result()


def test_controller_end_to_end(qapp, tmp_path, monkeypatch):
    from bulgu import app as app_mod
    from bulgu import autostart

    root = tmp_path / "ilk"
    samples.write_set(root)
    monkeypatch.setattr(paths, "default_roots", lambda: [str(root)])
    monkeypatch.setattr(autostart, "set_enabled", lambda enabled: None)
    conn = db.connect(paths.db_path())
    s = config.load(conn)
    s.pause_on_battery = s.pause_on_fullscreen = False
    s.min_free_gb = 0
    config.save(conn, s)
    conn.close()

    c = app_mod.Controller(qapp)
    try:
        assert [r.path for r in repo.list_roots(c.conn)] == [str(root)]
        assert _wait(qapp, lambda: repo.stats(c.conn).indexed == 8, timeout=60)
        c.window.present()
        c.window.box.setText("fesih")
        assert _wait(qapp, lambda: c.window.list.count() == 1)
        # izleme: yeni dosya kendiliğinden indekslenir
        (root / "canli.txt").write_text("izleme testi mandalina", encoding="utf-8")
        assert _wait(qapp, lambda: repo.get_file(c.conn, str(root / "canli.txt")) is not None
                     and repo.get_file(c.conn, str(root / "canli.txt")).status == "indexed",
                     timeout=30)
        # duraklat / sürdür
        c._set_paused(True)
        assert "Duraklat" in c.window.status.text()
        c._set_paused(False)
        # tüm indeksi sil
        c._wipe()
        assert _wait(qapp, lambda: repo.stats(c.conn).total == 0, timeout=30)
        assert c.service.user_paused.is_set()
    finally:
        c.quit()
