"""Uzantı → extractor eşlemesi ve tek giriş noktası."""
from __future__ import annotations

from dataclasses import replace
from typing import Callable

from . import docx, pdf, plaintext, structured, xlsx
from .base import ExtractResult, Limits

Extractor = Callable[[str, Limits], ExtractResult]

PLAIN_EXTS = {
    "txt", "sql", "csv", "tsv", "log", "md", "ini", "cfg", "conf", "yaml", "yml", "prn",
}
# Kod ve betikler de düz metin olarak okunur.
CODE_EXTS = {
    "py", "ps1", "psm1", "bat", "cmd", "sh", "js", "ts", "cs", "java", "kt", "go", "r",
    "scala", "html", "htm", "css", "toml", "properties", "dax", "m", "vb", "vbs", "bas",
}
EXTRACTORS: dict[str, Extractor] = {
    **{e: plaintext.extract for e in PLAIN_EXTS | CODE_EXTS},
    "json": structured.extract_json,
    "xml": structured.extract_xml,
    "pdf": pdf.extract,
    "docx": docx.extract,
    "xlsx": xlsx.extract,
    "xlsm": xlsx.extract,
}
SUPPORTED_EXTS = frozenset(EXTRACTORS)

# Arayüzdeki tür filtresi ve "tür:" sorgusu için gruplar.
TYPE_GROUPS: dict[str, tuple[str, ...]] = {
    "pdf": ("pdf",),
    "word": ("docx",),
    "excel": ("xlsx", "xlsm", "csv", "tsv"),
    "sql": ("sql",),
    "metin": tuple(sorted(PLAIN_EXTS - {"sql", "csv", "tsv"})),
    "veri": ("json", "xml", "csv", "tsv"),
    "kod": tuple(sorted(CODE_EXTS | {"sql"})),
}


def ext_of(name: str) -> str:
    dot = name.rfind(".")
    return name[dot + 1 :].lower() if dot > 0 else ""


def is_supported(name: str) -> bool:
    return ext_of(name) in SUPPORTED_EXTS


CAPPED_EXTS = frozenset(CODE_EXTS | {"json", "xml"})


def extract(path: str, limits: Limits) -> ExtractResult:
    ext = ext_of(path)
    if ext in CAPPED_EXTS and limits.code_max_chars < limits.max_chars:
        cap = limits.code_max_chars
        limits = replace(limits, max_chars=cap, max_text_bytes=min(limits.max_text_bytes, cap * 4))
    return EXTRACTORS[ext](path, limits)
