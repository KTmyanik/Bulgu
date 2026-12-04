"""PDF: pypdf ile sayfa sayfa; her sayfanın başına "[s.N]" işareti konur."""
from __future__ import annotations

import logging

from .base import CORRUPT, ENCRYPTED, NO_TEXT, ExtractError, ExtractResult, Limits, TextBuilder

# pypdf bozuk dosyalarda çok uyarı yazar; işçi süreç günlüğünü doldurmasın.
logging.getLogger("pypdf").setLevel(logging.ERROR)


def extract(path: str, limits: Limits) -> ExtractResult:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(path, strict=False)
        if reader.is_encrypted:
            # Birçok PDF yalnızca "sahip" parolasıyla korunur; boş kullanıcı parolası açar.
            try:
                if not reader.decrypt(""):
                    raise ExtractError(ENCRYPTED)
            except ExtractError:
                raise
            except Exception as exc:  # şifreleme algoritması desteklenmiyor vb.
                raise ExtractError(ENCRYPTED, str(exc)) from exc
        out = TextBuilder(limits.max_chars)
        any_text = False
        for number, page in enumerate(reader.pages, start=1):
            try:
                text = page.extract_text() or ""
            except Exception:  # tek bozuk sayfa bütün belgeyi düşürmesin
                text = ""
            if text.strip():
                any_text = True
                if not out.add(f"[s.{number}]\n{text}\n"):
                    break
    except ExtractError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ExtractError(CORRUPT, str(exc)) from exc
    if not any_text:
        raise ExtractError(NO_TEXT)
    return out.result()
