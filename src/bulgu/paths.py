"""Yerel veri yolları. Her şey kullanıcının yerel AppData klasöründe kalır (gezici profile girmez)."""
from __future__ import annotations

import os
from pathlib import Path

from . import APP_NAME

DB_NAME = "bulgu.db"


def _local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local"))


def app_dir() -> Path:
    """Veri klasörü. BULGU_HOME ile (test/geliştirme için) değiştirilebilir."""
    override = os.environ.get("BULGU_HOME")
    base = Path(override) if override else _local_appdata() / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def db_path() -> Path:
    return app_dir() / DB_NAME


def log_path() -> Path:
    return app_dir() / "bulgu.log"


def db_files(base: Path | None = None) -> list[Path]:
    """Veritabanı ve WAL yan dosyaları (tüm indeksi silerken kullanılır)."""
    db = (base or app_dir()) / DB_NAME
    return [db, db.with_name(DB_NAME + "-wal"), db.with_name(DB_NAME + "-shm")]


def default_roots() -> list[str]:
    """Belgeler, Masaüstü ve İndirilenler: Windows'a sorularak (OneDrive'a taşınmış olabilirler)."""
    found: list[str] = []
    try:
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        names = ["Personal", "Desktop", "{374DE290-123F-4565-9164-39C4925E467B}"]
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            for name in names:
                try:
                    value, _ = winreg.QueryValueEx(key, name)
                except OSError:
                    continue
                path = os.path.expandvars(value)
                if os.path.isdir(path) and path not in found:
                    found.append(path)
    except ImportError:  # Windows dışı (testler)
        pass
    if not found:
        for name in ("Documents", "Desktop", "Downloads"):
            p = Path.home() / name
            if p.is_dir():
                found.append(str(p))
    return found
