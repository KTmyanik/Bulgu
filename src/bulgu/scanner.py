"""Klasör tarama: hariç tutma kurallarını uygular, desteklenen dosyaları listeler."""
from __future__ import annotations

import fnmatch
import os
import threading
from dataclasses import dataclass
from typing import Callable, Iterator

from . import winapi
from .extract.registry import ext_of, is_supported


@dataclass
class Entry:
    path: str
    name: str
    ext: str
    size: int
    mtime_ns: int
    cloud_only: bool


class Excluder:
    """Ayraç içermeyen kural dosya/klasör adına (ör. `node_modules`, `~$*`), ayraç içeren
    kural tam yola uygulanır (ör. `D:\\Arşiv\\Eski`, `*\\yedek\\*`). Harf duyarsızdır."""

    def __init__(self, patterns: list[str], skip_dirs: list[str] | None = None) -> None:
        self._names: list[str] = []
        self._paths: list[str] = []
        for p in patterns:
            p = p.strip().lower().replace("/", "\\")
            if not p:
                continue
            (self._paths if "\\" in p else self._names).append(p.rstrip("\\"))
        # Başka bir köke ait alt klasörler: o kök kendisi tarar.
        self._skip = {os.path.normcase(d.rstrip("\\/")) for d in (skip_dirs or [])}

    def excluded(self, path: str, name: str) -> bool:
        low = name.lower()
        for pat in self._names:
            if low == pat or fnmatch.fnmatchcase(low, pat):
                return True
        if self._paths:
            lp = path.lower()
            for pat in self._paths:
                if lp == pat or lp.startswith(pat + "\\") or fnmatch.fnmatchcase(lp, pat):
                    return True
        return False

    def skip_dir(self, path: str) -> bool:
        return os.path.normcase(path) in self._skip


def entry_for(path: str, excluder: Excluder | None = None, root: str | None = None) -> Entry | None:
    """Tek bir dosya için Entry; desteklenmiyor, hariç ya da yoksa None.

    Hariç tutma kuralları yalnızca `root`un altındaki yol parçalarına uygulanır: kullanıcının
    bilerek seçtiği bir kök (ör. AppData altındaki bir klasör) kuralların dışında kalır.
    """
    name = os.path.basename(path)
    if not _encodable(path):
        return None
    if not is_supported(name) or (excluder and _excluded_anywhere(path, excluder, root)):
        return None
    try:
        st = os.stat(winapi.long_path(path))
    except OSError:
        return None
    if not os.path.isfile(winapi.long_path(path)):
        return None
    attrs = getattr(st, "st_file_attributes", 0)
    return Entry(path, name, ext_of(name), st.st_size, st.st_mtime_ns,
                 bool(attrs & winapi.CLOUD_ONLY_MASK))


def _encodable(text: str) -> bool:
    try:
        text.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def _excluded_anywhere(path: str, excluder: Excluder, root: str | None = None) -> bool:
    """Yolun kökten sonraki herhangi bir parçası hariç tutuluyor mu (izleme olayları için)."""
    parts = path.split("\\")
    first = len(root.rstrip("\\").split("\\")) + 1 if root else 1
    for i in range(first, len(parts) + 1):
        sub = "\\".join(parts[:i])
        if excluder.excluded(sub, parts[i - 1]):
            return True
    return False


def scan(
    base: str,
    excluder: Excluder,
    stop: threading.Event | None = None,
    on_error: Callable[[str, OSError], None] | None = None,
) -> Iterator[Entry]:
    """`base` altındaki desteklenen dosyalar. Sembolik bağlar ve junction'lar izlenmez.

    Bulut (OneDrive) dosyalarının içeriği okunmaz; öznitelikler yalnızca dizin listesinden
    gelir, bu yüzden tarama dosyanın indirilmesini tetiklemez.
    """
    stack = [base]
    while stack:
        if stop is not None and stop.is_set():
            return
        current = stack.pop()
        try:
            it = os.scandir(winapi.long_path(current))
        except OSError as exc:
            if on_error:
                on_error(current, exc)
            continue
        with it:
            for de in it:
                path = winapi.strip_long_prefix(de.path)
                name = de.name
                if not _encodable(path):
                    # Geçersiz UTF-16 içeren ad (nadir): veritabanına yazılamaz, atlanır.
                    if on_error:
                        on_error(path.encode("utf-8", "replace").decode(), OSError("geçersiz ad"))
                    continue
                try:
                    if de.is_symlink() or de.is_junction():
                        continue
                    is_dir = de.is_dir()
                except OSError:
                    continue
                if excluder.excluded(path, name):
                    continue
                if is_dir:
                    if not excluder.skip_dir(path):
                        stack.append(path)
                    continue
                if not is_supported(name):
                    continue
                try:
                    st = de.stat()
                except OSError as exc:
                    if on_error:
                        on_error(path, exc)
                    continue
                attrs = getattr(st, "st_file_attributes", 0)
                yield Entry(path, name, ext_of(name), st.st_size, st.st_mtime_ns,
                            bool(attrs & winapi.CLOUD_ONLY_MASK))
