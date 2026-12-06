"""Ayarlar: veritabanındaki `settings` tablosunda JSON değerler olarak durur."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, fields

DEFAULT_HOTKEY = "Ctrl+Alt+Space"

# İlk açılışta eklenen hariç tutma kuralları (docs/MIMARI.md §12.2).
# Ayraç içermeyen kural dosya/klasör adına, ayraç içeren kural tam yola uygulanır.
DEFAULT_EXCLUDES = [
    "node_modules",
    ".git",
    ".svn",
    ".venv",
    "venv",
    "__pycache__",
    "$RECYCLE.BIN",
    "System Volume Information",
    "AppData",
    "Windows",
    "Program Files",
    "Program Files (x86)",
    "ProgramData",
    "~$*",
    "*.tmp",
    # Paket ve araç önbellekleri: binlerce dosya, aranacak bilgi yok, indeksi şişirir.
    "anaconda3",
    "miniconda3",
    ".conda",
    "site-packages",
    "dist-packages",
    "bower_components",
    ".npm",
    ".cache",
    ".gradle",
    ".m2",
    ".nuget",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".idea",
    ".vs",
    "*.min.js",
]


@dataclass
class Settings:
    hotkey: str = DEFAULT_HOTKEY
    autostart: bool = True
    workers: int = 2
    max_file_mb: int = 50  # bundan büyük dosyalar yalnızca adlarıyla indekslenir
    max_text_mb: int = 20  # TXT/LOG/CSV gibi düz metinde okunacak en fazla bayt
    max_chars: int = 5_000_000  # dosya başına indekslenecek en fazla karakter
    xlsx_max_cells: int = 200_000
    # Dosya başına metin çıkarma: işlemci süresi (sn). Pilde Windows arka plan süreçlerini
    # yavaş çekirdeklerde çalıştırır; aynı iş 3-4 kat işlemci süresi tutabilir.
    timeout_s: int = 120
    pause_on_battery: bool = True
    pause_on_fullscreen: bool = True
    min_free_gb: float = 2.0
    network_scan_hours: int = 24  # ağ paylaşımları yalnızca bu aralıkla taranır
    first_run_done: bool = False


def load(conn: sqlite3.Connection) -> Settings:
    rows = dict(conn.execute("SELECT key, value FROM settings").fetchall())
    values = {}
    for f in fields(Settings):
        if f.name in rows:
            try:
                values[f.name] = json.loads(rows[f.name])
            except ValueError:
                pass
    return Settings(**values)


def save(conn: sqlite3.Connection, settings: Settings) -> None:
    with conn:
        conn.executemany(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            [(k, json.dumps(v)) for k, v in asdict(settings).items()],
        )
