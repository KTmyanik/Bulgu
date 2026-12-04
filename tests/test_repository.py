from bulgu import config
from bulgu.index import db, repository as repo
from bulgu.normalize import normalize


def _add(conn, root_id, path, text, **kw):
    name = path.rsplit("\\", 1)[-1]
    with conn:
        return repo.upsert_file(
            conn, root_id=root_id, path=path, name=name, ext=name.rsplit(".", 1)[-1],
            size=kw.get("size", 10), mtime_ns=kw.get("mtime_ns", 1), status=repo.INDEXED,
            text=text,
        )


def _match(conn, q):
    return [r[0] for r in conn.execute("SELECT rowid FROM fts WHERE fts MATCH ?", (q,))]


def test_fts_support():
    db.check_fts_support()


def test_schema_version(conn):
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


def test_turkish_search_through_normalize(conn):
    rid = repo.add_root(conn, r"C:\Belgeler")
    a = _add(conn, rid, r"C:\Belgeler\a.txt", "IŞIK raporu ve İSTANBUL şubesi")
    b = _add(conn, rid, r"C:\Belgeler\b.sql", "EXEC sp_KrediLimit @musteri = 1")
    assert _match(conn, f'"{normalize("ışık")}"') == [a]
    assert _match(conn, f'"{normalize("istanbul")}"') == [a]
    assert _match(conn, '"isik"') == [a]
    assert _match(conn, '"kredilimit"') == [b]


def test_upsert_replaces_index(conn):
    rid = repo.add_root(conn, r"C:\x")
    fid = _add(conn, rid, r"C:\x\a.txt", "eski metin")
    assert _add(conn, rid, r"C:\x\a.txt", "yeni içerik") == fid
    assert _match(conn, '"eski"') == []
    assert _match(conn, '"yeni"') == [fid]
    assert repo.get_text(conn, fid) == "yeni içerik"


def test_delete_path_removes_subtree_only(conn):
    rid = repo.add_root(conn, r"C:\x")
    a = _add(conn, rid, r"C:\x\d\a.txt", "alfa")
    b = _add(conn, rid, r"C:\x\d2\b.txt", "alfa")
    with conn:
        assert repo.delete_path(conn, r"C:\x\d") == 1
    assert _match(conn, '"alfa"') == [b]
    assert repo.get_text(conn, a) is None


def test_move_keeps_text(conn):
    rid = repo.add_root(conn, r"C:\x")
    fid = _add(conn, rid, r"C:\x\eski_ad.txt", "bütçe tablosu")
    with conn:
        repo.move_file(conn, fid, root_id=rid, path=r"C:\x\yeni_ad.txt", name="yeni_ad.txt",
                       ext="txt", seen_at=repo.now_iso())
    assert repo.get_file(conn, r"C:\x\yeni_ad.txt").id == fid
    assert _match(conn, 'name:"yeni"') == [fid]
    assert _match(conn, '"butce"') == [fid]


def test_remove_root_cascades(conn):
    rid = repo.add_root(conn, r"C:\x")
    _add(conn, rid, r"C:\x\a.txt", "alfa")
    repo.remove_root(conn, rid)
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM contents").fetchone()[0] == 0
    assert _match(conn, '"alfa"') == []


def test_history_dedupes(conn):
    for q in ["a", "b", "a"]:
        repo.add_history(conn, q)
    assert sorted(repo.history(conn)) == ["a", "b"]


def test_settings_roundtrip(conn):
    s = config.load(conn)
    assert s.hotkey == config.DEFAULT_HOTKEY
    s.workers = 3
    config.save(conn, s)
    assert config.load(conn).workers == 3


def test_file_db_uses_wal(tmp_path):
    c = db.connect(tmp_path / "t.db")
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    c.close()
