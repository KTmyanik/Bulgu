import time
from types import SimpleNamespace

from bulgu import paths, watcher as watcher_mod
from bulgu.watcher import Watcher


def ev(kind, src, dest=None, is_dir=False):
    return SimpleNamespace(event_type=kind, src_path=src, dest_path=dest or "", is_directory=is_dir)


def ready(w):
    w._last_event -= watcher_mod.QUIET_S + 0.1
    return w.take_ready()


def test_waits_for_quiet_period():
    w = Watcher()
    w._on_event(ev("modified", r"C:\b\a.txt"))
    assert w.take_ready() == []  # henüz sessiz kalınmadı
    assert ready(w) == [("modified", r"C:\b\a.txt", None)]
    assert w.take_ready() == []


def test_repeated_events_collapse():
    w = Watcher()
    for _ in range(5):
        w._on_event(ev("modified", r"C:\b\a.docx"))
    assert len(ready(w)) == 1


def test_unsupported_files_ignored_but_dirs_kept():
    w = Watcher()
    w._on_event(ev("created", r"C:\b\resim.png"))
    w._on_event(ev("modified", r"C:\b\klasor", is_dir=True))
    w._on_event(ev("created", r"C:\b\klasor2", is_dir=True))
    assert ready(w) == [("created", r"C:\b\klasor2", None)]


def test_office_save_pattern():
    """Word: geçici dosyaya yazar, eskisini siler, geçiciyi asıl ada taşır."""
    w = Watcher()
    w._on_event(ev("deleted", r"C:\b\Rapor.docx"))
    w._on_event(ev("moved", r"C:\b\~WRL0001.tmp", r"C:\b\Rapor.docx"))
    w._on_event(ev("modified", r"C:\b\Rapor.docx"))
    items = ready(w)
    assert items == [("moved", r"C:\b\~WRL0001.tmp", r"C:\b\Rapor.docx")]


def test_own_database_ignored(monkeypatch, tmp_path):
    w = Watcher()
    db = str(paths.app_dir() / "notlar.txt")
    w._on_event(ev("modified", db))
    assert ready(w) == []


def test_deletes_come_first():
    w = Watcher()
    w._on_event(ev("created", r"C:\b\yeni.txt"))
    w._on_event(ev("deleted", r"C:\b\eski.txt"))
    assert [i[0] for i in ready(w)] == ["deleted", "created"]


def test_real_watch(tmp_path):
    """Gerçek ReadDirectoryChangesW ile bir dosya oluşturma olayı."""
    w = Watcher()
    assert w.start([str(tmp_path)]) == []
    try:
        time.sleep(0.3)
        (tmp_path / "izlenen.txt").write_text("x", encoding="utf-8")
        end = time.time() + 10
        items = []
        while time.time() < end and not items:
            time.sleep(0.2)
            w._last_event -= watcher_mod.QUIET_S
            items = w.take_ready()
        assert any(i[1].endswith("izlenen.txt") for i in items)
    finally:
        w.stop()
