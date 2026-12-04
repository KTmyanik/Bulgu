"""Veritabanı işlemleri: kökler, hariç tutma kuralları, dosya kayıtları, metin ve FTS indeksi."""
from __future__ import annotations

import sqlite3
import zlib
from dataclasses import dataclass
from datetime import datetime

from ..normalize import normalize

# files.status değerleri
PENDING = "pending"
INDEXED = "indexed"
PARTIAL = "partial"  # sınır aşıldı; okunan kısım indekslendi
FAILED = "failed"  # içerik okunamadı (reason'da neden); adı yine aranabilir
SKIPPED = "skipped"  # bilerek okunmadı (bulutta, çok büyük); adı aranabilir


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class Root:
    id: int
    path: str
    enabled: bool
    last_scan: str | None


@dataclass
class FileRow:
    id: int
    root_id: int
    path: str
    name: str
    ext: str
    size: int
    mtime_ns: int
    hash: str | None
    status: str
    reason: str | None


# ---- kökler ---------------------------------------------------------------------------
def list_roots(conn: sqlite3.Connection, enabled_only: bool = False) -> list[Root]:
    sql = "SELECT id, path, enabled, last_scan FROM roots"
    if enabled_only:
        sql += " WHERE enabled = 1"
    return [Root(r[0], r[1], bool(r[2]), r[3]) for r in conn.execute(sql + " ORDER BY path")]


def add_root(conn: sqlite3.Connection, path: str) -> int:
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO roots(path, added_at) VALUES(?, ?)", (path, now_iso())
        )
    return conn.execute("SELECT id FROM roots WHERE path = ?", (path,)).fetchone()[0]


def remove_root(conn: sqlite3.Connection, root_id: int) -> None:
    with conn:
        _delete_files_where(conn, "root_id = ?", (root_id,))
        conn.execute("DELETE FROM roots WHERE id = ?", (root_id,))


def set_root_enabled(conn: sqlite3.Connection, root_id: int, enabled: bool) -> None:
    with conn:
        conn.execute("UPDATE roots SET enabled = ? WHERE id = ?", (int(enabled), root_id))


def mark_root_scanned(conn: sqlite3.Connection, root_id: int, when: str) -> None:
    with conn:
        conn.execute("UPDATE roots SET last_scan = ? WHERE id = ?", (when, root_id))


# ---- hariç tutma ----------------------------------------------------------------------
def list_excludes(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT pattern FROM excludes ORDER BY pattern")]


def set_excludes(conn: sqlite3.Connection, patterns: list[str]) -> None:
    with conn:
        conn.execute("DELETE FROM excludes")
        conn.executemany(
            "INSERT OR IGNORE INTO excludes(pattern) VALUES(?)",
            [(p.strip(),) for p in patterns if p.strip()],
        )


# ---- dosyalar -------------------------------------------------------------------------
_FILE_COLS = "id, root_id, path, name, ext, size, mtime_ns, hash, status, reason"


def _file(row) -> FileRow:
    return FileRow(*row)


def files_of_root(conn: sqlite3.Connection, root_id: int) -> dict[str, FileRow]:
    """Kökteki dosyalar; anahtar küçük harfe çevrilmiş yol (Windows yolları harf duyarsız)."""
    rows = conn.execute(f"SELECT {_FILE_COLS} FROM files WHERE root_id = ?", (root_id,))
    return {r[2].lower(): _file(r) for r in rows}


def get_file(conn: sqlite3.Connection, path: str) -> FileRow | None:
    row = conn.execute(f"SELECT {_FILE_COLS} FROM files WHERE path = ?", (path,)).fetchone()
    return _file(row) if row else None


def get_file_by_id(conn: sqlite3.Connection, file_id: int) -> FileRow | None:
    row = conn.execute(f"SELECT {_FILE_COLS} FROM files WHERE id = ?", (file_id,)).fetchone()
    return _file(row) if row else None


def upsert_file(
    conn: sqlite3.Connection,
    *,
    root_id: int,
    path: str,
    name: str,
    ext: str,
    size: int,
    mtime_ns: int,
    status: str,
    reason: str | None = None,
    hash: str | None = None,
    text: str | None = None,
    seen_at: str | None = None,
) -> int:
    """Dosya kaydını yazar ve indeksini günceller. Çağıran işlem (transaction) yönetir.

    `text` None ise içerik indekslenmez (yalnızca ad). Önceki içerik silinir.
    """
    seen = seen_at or now_iso()
    indexed_at = now_iso() if status in (INDEXED, PARTIAL, FAILED, SKIPPED) else None
    row = conn.execute("SELECT id, status FROM files WHERE path = ?", (path,)).fetchone()
    if row:
        file_id = row[0]
        conn.execute(
            "UPDATE files SET root_id=?, path=?, name=?, ext=?, size=?, mtime_ns=?, hash=?, "
            "status=?, reason=?, indexed_at=?, seen_at=? WHERE id=?",
            (root_id, path, name, ext, size, mtime_ns, hash, status, reason, indexed_at, seen,
             file_id),
        )
        if row[1] != PENDING:  # bekleyen kayıtların FTS satırı yoktur
            conn.execute("DELETE FROM fts WHERE rowid = ?", (file_id,))
    else:
        file_id = conn.execute(
            "INSERT INTO files(root_id, path, name, ext, size, mtime_ns, hash, status, reason, "
            "indexed_at, seen_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (root_id, path, name, ext, size, mtime_ns, hash, status, reason, indexed_at, seen),
        ).lastrowid
    if status == PENDING:
        # Bekleyen dosya henüz indekse girmez: sonucu gelince tek seferde yazılır (bir FTS
        # ekleme + silme çiftinden kaçınılır; büyük indekste pahalıdır).
        return file_id
    if text:
        conn.execute(
            "INSERT OR REPLACE INTO contents(file_id, text_z) VALUES(?, ?)",
            (file_id, zlib.compress(text.encode("utf-8"), 6)),
        )
    elif row:
        conn.execute("DELETE FROM contents WHERE file_id = ?", (file_id,))
    conn.execute(
        "INSERT INTO fts(rowid, name, body) VALUES(?, ?, ?)",
        (file_id, normalize(name), normalize(text) if text else ""),
    )
    return file_id


def move_file(
    conn: sqlite3.Connection, file_id: int, *, root_id: int, path: str, name: str, ext: str,
    seen_at: str,
) -> None:
    """Taşınan/yeniden adlandırılan dosya: metni yeniden çıkarmadan yolunu günceller."""
    conn.execute(
        "UPDATE files SET root_id=?, path=?, name=?, ext=?, seen_at=? WHERE id=?",
        (root_id, path, name, ext, seen_at, file_id),
    )
    status = conn.execute("SELECT status FROM files WHERE id = ?", (file_id,)).fetchone()
    if status is None or status[0] == PENDING:
        return  # bekleyen kaydın FTS satırı yok; sonucu gelince yazılır
    text = get_text(conn, file_id)
    conn.execute("DELETE FROM fts WHERE rowid = ?", (file_id,))
    conn.execute(
        "INSERT INTO fts(rowid, name, body) VALUES(?, ?, ?)",
        (file_id, normalize(name), normalize(text) if text else ""),
    )


def touch_files(conn: sqlite3.Connection, ids: list[int], seen_at: str) -> None:
    conn.executemany("UPDATE files SET seen_at = ? WHERE id = ?", [(seen_at, i) for i in ids])


def update_mtime(conn: sqlite3.Connection, file_id: int, size: int, mtime_ns: int,
                 seen_at: str) -> None:
    conn.execute(
        "UPDATE files SET size=?, mtime_ns=?, seen_at=? WHERE id=?",
        (size, mtime_ns, seen_at, file_id),
    )


def _delete_files_where(conn: sqlite3.Connection, where: str, params: tuple) -> int:
    ids = [r[0] for r in conn.execute(f"SELECT id FROM files WHERE {where}", params)]
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        marks = ",".join("?" * len(chunk))
        conn.execute(f"DELETE FROM fts WHERE rowid IN ({marks})", chunk)
        conn.execute(f"DELETE FROM contents WHERE file_id IN ({marks})", chunk)
        conn.execute(f"DELETE FROM files WHERE id IN ({marks})", chunk)
    return len(ids)


def delete_files(conn: sqlite3.Connection, ids: list[int]) -> int:
    total = 0
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        total += _delete_files_where(conn, f"id IN ({','.join('?' * len(chunk))})", tuple(chunk))
    return total


def delete_path(conn: sqlite3.Connection, path: str) -> int:
    """Dosyayı ya da klasörün altındaki her şeyi siler."""
    prefix = path.rstrip("\\/") + "\\"
    like = prefix.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    return _delete_files_where(
        conn, "path = ? OR path LIKE ? ESCAPE '!'", (path, like)
    )


def delete_unseen(conn: sqlite3.Connection, root_id: int, scan_started: str) -> int:
    """Bu taramada görülmeyen (silinmiş) dosyaları kaldırır."""
    return _delete_files_where(conn, "root_id = ? AND seen_at < ?", (root_id, scan_started))


def get_text(conn: sqlite3.Connection, file_id: int) -> str | None:
    row = conn.execute("SELECT text_z FROM contents WHERE file_id = ?", (file_id,)).fetchone()
    return zlib.decompress(row[0]).decode("utf-8") if row else None


def clear_index(conn: sqlite3.Connection) -> None:
    """Kökler, kurallar ve ayarlar kalır; bütün dosya kayıtları ve indeks silinir."""
    with conn:
        conn.execute("DELETE FROM fts")
        conn.execute("DELETE FROM contents")
        conn.execute("DELETE FROM files")
        conn.execute("UPDATE roots SET last_scan = NULL")


# ---- istatistik ve geçmiş -------------------------------------------------------------
@dataclass
class Stats:
    total: int
    indexed: int
    partial: int
    failed: int
    skipped: int
    pending: int
    by_ext: list[tuple[str, int]]
    last_scan: str | None


def stats(conn: sqlite3.Connection) -> Stats:
    counts = dict(conn.execute("SELECT status, COUNT(*) FROM files GROUP BY status").fetchall())
    by_ext = conn.execute(
        "SELECT ext, COUNT(*) FROM files GROUP BY ext ORDER BY COUNT(*) DESC"
    ).fetchall()
    last = conn.execute("SELECT MAX(last_scan) FROM roots").fetchone()[0]
    return Stats(
        total=sum(counts.values()),
        indexed=counts.get(INDEXED, 0),
        partial=counts.get(PARTIAL, 0),
        failed=counts.get(FAILED, 0),
        skipped=counts.get(SKIPPED, 0),
        pending=counts.get(PENDING, 0),
        by_ext=[(e, n) for e, n in by_ext],
        last_scan=last,
    )


def problem_files(conn: sqlite3.Connection, limit: int = 5000) -> list[tuple[str, str, str]]:
    """(yol, durum, neden): içeriği okunamayan ya da kısmen okunan dosyalar."""
    return conn.execute(
        "SELECT path, status, COALESCE(reason, '') FROM files "
        "WHERE status IN (?, ?, ?) ORDER BY status, reason, path LIMIT ?",
        (FAILED, PARTIAL, SKIPPED, limit),
    ).fetchall()


def add_history(conn: sqlite3.Connection, query: str, keep: int = 200) -> None:
    query = query.strip()
    if not query:
        return
    with conn:
        conn.execute(
            "INSERT INTO search_history(query, at) VALUES(?, ?) "
            "ON CONFLICT(query) DO UPDATE SET at = excluded.at",
            (query, now_iso()),
        )
        conn.execute(
            "DELETE FROM search_history WHERE id NOT IN "
            "(SELECT id FROM search_history ORDER BY at DESC LIMIT ?)",
            (keep,),
        )


def history(conn: sqlite3.Connection, limit: int = 50) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            "SELECT query FROM search_history ORDER BY at DESC, id DESC LIMIT ?", (limit,)
        )
    ]


def clear_history(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("DELETE FROM search_history")
