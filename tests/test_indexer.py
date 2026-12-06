"""Uçtan uca: geçici klasörde dosya oluştur, indeksle, ara; değiştir, taşı, sil."""
import os
import time

import pytest

from bulgu import config, samples
from bulgu.extract import base
from bulgu.index import db
from bulgu.index import repository as repo
from bulgu.indexer import Indexer
from bulgu.search import search


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "belgeler"
    files = samples.write_set(root)
    dbp = tmp_path / "bulgu.db"
    conn = db.connect(dbp)
    repo.add_root(conn, str(root))
    repo.set_excludes(conn, config.DEFAULT_EXCLUDES)
    settings = config.load(conn)
    settings.pause_on_battery = settings.pause_on_fullscreen = False
    settings.min_free_gb = 0
    ix = Indexer(dbp, settings)
    yield root, files, conn, ix
    ix.close()
    conn.close()


def names(conn, q, **kw):
    return sorted(h.name for h in search(conn, q, **kw).hits)


def test_full_index_and_search(env):
    root, files, conn, ix = env
    s = ix.run_full()
    assert s.indexed == len(files) and s.failed == 0
    assert names(conn, "ışık") == ["notlar.txt"]
    assert names(conn, "IŞIK") == ["notlar.txt"]
    assert names(conn, "isik") == ["notlar.txt"]
    assert names(conn, "kredilimit") == ["prosedur.sql"]
    assert names(conn, "Akdeniz") == ["Kredi Risk Raporu.docx", "musteriler.csv"]
    assert names(conn, "Akdeniz tür:word") == ["Kredi Risk Raporu.docx"]
    assert names(conn, "Akdeniz -limit") == ["musteriler.csv"]
    assert names(conn, '"kredi riski"') == ["Kredi Risk Raporu.docx"]
    assert names(conn, "ad:bütçe") == ["Bütçe 2026.xlsx"]
    assert names(conn, "fesih") == ["sozlesme.pdf"]


def test_snippets_keep_original_spelling(env):
    root, files, conn, ix = env
    ix.run_full()
    hit = search(conn, "istanbul").hits[0]
    sn = hit.snippets[0]
    s, e = sn.spans[0]
    assert sn.text[s:e] == "İSTANBUL"
    pdf = search(conn, "fesih").hits[0]
    assert pdf.snippets[0].location == "s.2"
    xl = search(conn, "personel").hits[0]
    assert xl.snippets[0].text.startswith("Ocak!")


def test_short_term_needs_long_term(env):
    root, files, conn, ix = env
    ix.run_full()
    assert search(conn, "TL").error
    assert names(conn, "limiti TL") == ["Kredi Risk Raporu.docx"]


def test_second_run_is_incremental(env):
    root, files, conn, ix = env
    ix.run_full()
    s = ix.run_full()
    assert s.indexed == 0 and s.unchanged == len(files)


def test_modify_move_delete(env):
    root, files, conn, ix = env
    ix.run_full()
    # değiştir
    files["txt"].write_text("yepyeni karpuz içeriği", encoding="utf-8")
    os.utime(files["txt"], ns=(time.time_ns(), time.time_ns() + 10**9))
    # taşı (aynı ad, başka klasör)
    sub = root / "arsiv"
    sub.mkdir()
    moved = sub / files["pdf"].name
    files["pdf"].rename(moved)
    # sil
    files["json"].unlink()
    s = ix.run_full()
    assert s.indexed == 1 and s.moved == 1 and s.deleted == 1
    assert names(conn, "karpuz") == ["notlar.txt"]
    assert names(conn, "ışık") == []
    assert [h.path for h in search(conn, "fesih").hits] == [str(moved)]
    assert names(conn, "rapor-db") == []


def test_touch_without_change_does_not_reextract(env):
    root, files, conn, ix = env
    ix.run_full()
    os.utime(files["sql"], ns=(time.time_ns(), time.time_ns() + 10**9))
    s = ix.run_full()
    assert s.indexed == 0 and s.unchanged == len(files)


def test_excludes(env):
    root, files, conn, ix = env
    (root / "node_modules").mkdir()
    (root / "node_modules" / "paket.txt").write_text("gizlenecek kelime", encoding="utf-8")
    (root / "~$Rapor.docx").write_bytes(b"kilit")
    ix.run_full()
    assert names(conn, "gizlenecek") == []
    assert repo.get_file(conn, str(root / "~$Rapor.docx")) is None


def test_failed_files_are_recorded_and_name_searchable(env):
    root, files, conn, ix = env
    (root / "sifreli.docx").write_bytes(base.OLE_MAGIC + b"\x00" * 100)
    s = ix.run_full()
    assert s.failed == 1
    row = repo.get_file(conn, str(root / "sifreli.docx"))
    assert row.status == repo.FAILED and row.reason == base.ENCRYPTED
    assert names(conn, "sifreli") == ["sifreli.docx"]


def test_too_large_is_name_only(env):
    root, files, conn, ix = env
    ix.settings.max_file_mb = 0
    ix.run_full()
    assert repo.get_file(conn, str(files["txt"])).reason == base.TOO_LARGE
    assert names(conn, "ışık") == []
    assert names(conn, "notlar") == ["notlar.txt"]


def test_unavailable_root_keeps_records(env, tmp_path):
    root, files, conn, ix = env
    ix.run_full()
    root.rename(tmp_path / "takili_degil")
    s = ix.run_full()
    assert s.roots_unavailable == [str(root)]
    assert names(conn, "ışık") == ["notlar.txt"]


def test_nested_roots_do_not_fight(env):
    root, files, conn, ix = env
    sub = root / "alt"
    sub.mkdir()
    (sub / "ic.txt").write_text("iç klasör metni", encoding="utf-8")
    repo.add_root(conn, str(sub))
    ix.run_full()
    ix.run_full()
    row = repo.get_file(conn, str(sub / "ic.txt"))
    assert row.root_id == repo.add_root(conn, str(sub))
    assert names(conn, "klasör metni") == ["ic.txt"]


def test_resume_pending(env):
    root, files, conn, ix = env
    import threading

    stop = threading.Event()
    stop.set()
    ix.run_full(stop)  # hemen durdu
    ix.run_full()
    assert repo.stats(conn).pending == 0
    assert names(conn, "ışık") == ["notlar.txt"]


def test_office_save_via_temp_file(env):
    root, files, conn, ix = env
    ix.run_full()
    target = files["docx"]
    tmp = root / "~WRL0001.tmp"
    samples.write_docx(tmp, ["Yeni sürüm: ayva bahçesi"])
    target.unlink()
    tmp.rename(target)
    ix.process_changes([("moved", str(tmp), str(target))])
    assert names(conn, "ayva") == ["Kredi Risk Raporu.docx"]
    assert names(conn, "kredi riski") == []


def test_process_changes(env):
    root, files, conn, ix = env
    ix.run_full()
    new = root / "yeni.txt"
    new.write_text("zeytin hasadı", encoding="utf-8")
    ix.process_changes([("created", str(new), None)])
    assert names(conn, "zeytin") == ["yeni.txt"]
    renamed = root / "yeni2.txt"
    new.rename(renamed)
    ix.process_changes([("moved", str(new), str(renamed))])
    assert [h.path for h in search(conn, "zeytin").hits] == [str(renamed)]
    renamed.unlink()
    ix.process_changes([("deleted", str(renamed), None)])
    assert names(conn, "zeytin") == []
    # klasör taşıma: kayıtlar yeni yola geçer
    d = root / "d1"
    d.mkdir()
    (d / "a.txt").write_text("armut", encoding="utf-8")
    ix.process_changes([("created", str(d), None)])
    d2 = root / "d2"
    d.rename(d2)
    ix.process_changes([("moved", str(d), str(d2))])
    assert [h.path for h in search(conn, "armut").hits] == [str(d2 / "a.txt")]


def test_lone_surrogate_in_json_does_not_stop_indexing(env):
    root, files, conn, ix = env
    # JSON kaçışı olarak yarım emoji: json.loads eşi olmayan bir vekil karakter üretir.
    (root / "emoji.json").write_text(r'{"not": "yarım \ud83d emoji ve armut"}', encoding="utf-8")
    s = ix.run_full()
    assert s.failed == 0
    assert names(conn, "armut") == ["emoji.json"]


def test_one_failing_write_does_not_stop_the_run(env, monkeypatch):
    root, files, conn, ix = env
    real = repo.upsert_file

    def flaky(c, **kw):
        if kw["name"] == "notlar.txt" and kw["status"] == repo.INDEXED:
            raise RuntimeError("yapay hata")
        return real(c, **kw)

    monkeypatch.setattr(repo, "upsert_file", flaky)
    s = ix.run_full()
    assert s.failed == 1 and s.indexed == len(files) - 1
    assert repo.get_file(conn, str(files["txt"])).reason == base.ERROR
    assert names(conn, "fesih") == ["sozlesme.pdf"]


def test_battery_pause_only_when_low_and_manual_scan_ignores_it(env, monkeypatch):
    from bulgu import winapi

    root, files, conn, ix = env
    ix.settings.pause_on_battery = True
    monkeypatch.setattr(winapi, "battery_low", lambda threshold=30: False)
    assert ix.auto_pause_reason() is None  # pille ama pil yeterli: çalışır
    monkeypatch.setattr(winapi, "battery_low", lambda threshold=30: True)
    assert ix.auto_pause_reason()
    s = ix.run_full(manual=True)  # "Şimdi tara": pili beklemez
    assert s.indexed == len(files)
    assert ix.auto_pause_reason()  # elle tarama bitince koşul yeniden geçerli


def test_old_wall_clock_timeouts_are_retried_after_upgrade(env, tmp_path):
    root, files, conn, ix = env
    ix.run_full()
    row = repo.get_file(conn, str(files["xlsx"]))
    # 0.1.1'deki gibi: pille kısılan işçi saat süresini aştı, dosya "okunamadı" kaldı.
    conn.execute("UPDATE files SET status = ?, reason = ? WHERE id = ?",
                 (repo.FAILED, base.TIMEOUT, row.id))
    conn.execute("DELETE FROM contents WHERE file_id = ?", (row.id,))
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('timeout_s', '30')")
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    db.connect(tmp_path / "bulgu.db").close()  # açılışta v2 geçişi çalışır
    assert config.load(conn).timeout_s == 120
    s = ix.run_full()
    assert s.indexed == 1
    assert repo.get_file(conn, str(files["xlsx"])).status == repo.INDEXED
    assert names(conn, "personel") == ["Bütçe 2026.xlsx"]


def test_cheap_files_are_extracted_first(env, monkeypatch):
    root, files, conn, ix = env
    import bulgu.indexer as indexer_mod

    order = []
    real = indexer_mod.Indexer._extract_all

    def spy(self, root_, work, stop):
        order.extend(e.name for e, _ in work)
        return real(self, root_, work, stop)

    monkeypatch.setattr(indexer_mod.Indexer, "_extract_all", spy)
    ix.run_full()
    assert order.index("notlar.txt") < order.index("sozlesme.pdf")
    assert order[-1] in ("sozlesme.pdf", "Bütçe 2026.xlsx", "Kredi Risk Raporu.docx")
