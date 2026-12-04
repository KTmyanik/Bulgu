"""Düz metin: TXT, SQL, CSV, LOG, MD... Kodlama tespitiyle."""
from __future__ import annotations

import codecs
import os

from .base import BINARY, ExtractError, ExtractResult, Limits

_BOMS = [
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
]


def decode_bytes(data: bytes) -> str:
    """BOM → UTF-8 → cp1254 (Türkçe Windows). İkili veri ise ExtractError(BINARY)."""
    for bom, enc in _BOMS:
        if data.startswith(bom):
            return data.decode(enc, errors="replace")
    if b"\x00" in data[:8192]:
        # BOM'suz UTF-16 olabilir: ASCII ağırlıklı metinde baytların yarısı NUL olur.
        sample = data[:8192]
        if sample[1::2].count(0) > len(sample) * 0.4:
            return data.decode("utf-16-le", errors="replace")
        if sample[0::2].count(0) > len(sample) * 0.4:
            return data.decode("utf-16-be", errors="replace")
        raise ExtractError(BINARY)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        # Sınırda kesilmiş çok baytlı karakter: kesik kısmı at.
        if exc.start >= len(data) - 4:
            return data[: exc.start].decode("utf-8")
    return data.decode("cp1254", errors="replace")


def read_text(path: str, limits: Limits) -> tuple[str, bool]:
    """(metin, kesildi mi)."""
    with open(path, "rb") as f:
        # read(n) n baytlık tampon ayırır: sınırı değil gerçek boyutu iste.
        size = os.fstat(f.fileno()).st_size
        data = f.read(min(size, limits.max_text_bytes) + 1)
    truncated = len(data) > limits.max_text_bytes
    if truncated:
        data = data[: limits.max_text_bytes]
    text = decode_bytes(data)
    if len(text) > limits.max_chars:
        text, truncated = text[: limits.max_chars], True
    return text, truncated


def extract(path: str, limits: Limits) -> ExtractResult:
    text, truncated = read_text(path, limits)
    return ExtractResult(text, truncated)
