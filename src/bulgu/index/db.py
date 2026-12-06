"""SQLite bağlantısı ve şema göçleri."""
from __future__ import annotations

import sqlite3
from pathlib import Path

_MIGRATIONS: list[str] = [
    # v1: çekirdek şema (docs/MIMARI.md §6)
    """
    CREATE TABLE roots (
        id        INTEGER PRIMARY KEY,
        path      TEXT NOT NULL UNIQUE COLLATE NOCASE,
        enabled   INTEGER NOT NULL DEFAULT 1,
        added_at  TEXT NOT NULL,
        last_scan TEXT
    );
    CREATE TABLE excludes (
        id       INTEGER PRIMARY KEY,
        pattern  TEXT NOT NULL UNIQUE COLLATE NOCASE
    );
    CREATE TABLE files (
        id          INTEGER PRIMARY KEY,
        root_id     INTEGER NOT NULL REFERENCES roots(id) ON DELETE CASCADE,
        path        TEXT NOT NULL UNIQUE COLLATE NOCASE,
        name        TEXT NOT NULL,
        ext         TEXT NOT NULL,
        size        INTEGER NOT NULL,
        mtime_ns    INTEGER NOT NULL,
        hash        TEXT,
        status      TEXT NOT NULL,
        reason      TEXT,
        indexed_at  TEXT,
        seen_at     TEXT NOT NULL
    );
    CREATE INDEX files_status ON files(status);
    CREATE INDEX files_root   ON files(root_id);
    CREATE INDEX files_match  ON files(name, size, mtime_ns);
    CREATE TABLE contents (
        file_id  INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
        text_z   BLOB NOT NULL
    );
    CREATE VIRTUAL TABLE fts USING fts5(
        name,
        body,
        content = '',
        contentless_delete = 1,
        tokenize = 'trigram'
    );
    -- Ad sütunundaki eşleşme gövdedekinden 4 kat değerli; ORDER BY rank böylece hızlı çalışır.
    INSERT INTO fts(fts, rank) VALUES('rank', 'bm25(4.0, 1.0)');
    CREATE TABLE search_history (
        id     INTEGER PRIMARY KEY,
        query  TEXT NOT NULL UNIQUE,
        at     TEXT NOT NULL
    );
    CREATE TABLE settings (
        key    TEXT PRIMARY KEY,
        value  TEXT NOT NULL
    );
    """,
    # v2: 0.1.1'e kadar süre sınırı saat süresiyle ölçülüyordu; pille çalışırken sağlam dosyalar
    # da "süre aşıldı" sayıldı. Boyut geçersiz yapılır: sonraki taramada yeniden okunurlar.
    """
    UPDATE files SET size = -1 WHERE reason = 'timeout';
    """,
    # v3: varsayılan süre sınırı 30 → 120 sn işlemci süresi (kullanıcı değiştirmediyse); süre
    # aşan dosyalar yeni sınırla yeniden denenir.
    """
    UPDATE settings SET value = '120' WHERE key = 'timeout_s' AND value = '30';
    UPDATE files SET size = -1 WHERE reason = 'timeout';
    """,
]

SCHEMA_VERSION = len(_MIGRATIONS)


class FtsUnavailable(RuntimeError):
    """Bu SQLite derlemesinde FTS5 trigram ya da contentless_delete yok."""


def connect(path: Path | str) -> sqlite3.Connection:
    """Veritabanını açar, gerekiyorsa şemayı kurar. ':memory:' testlerde kullanılır."""
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    # Silinen belge metni dosyada kalmasın.
    conn.execute("PRAGMA secure_delete = ON")
    _migrate(conn)
    return conn


def check_fts_support() -> None:
    """FTS5 trigram + contentless_delete desteğini doğrular (SQLite 3.43+)."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE t USING fts5(x, content='', contentless_delete=1, "
            "tokenize='trigram')"
        )
    except sqlite3.OperationalError as exc:
        raise FtsUnavailable(
            f"SQLite {sqlite3.sqlite_version}: FTS5 trigram desteği yok ({exc})"
        ) from exc
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for i in range(version, len(_MIGRATIONS)):
        conn.executescript(_MIGRATIONS[i])
        conn.execute(f"PRAGMA user_version = {i + 1}")
        conn.commit()
