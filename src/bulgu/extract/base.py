"""Metin çıkarma ortak türleri.

Her extractor bir dosya yolu ve sınırlar alır, `ExtractResult` döner ya da `ExtractError`
fırlatır. Extractor'lar işçi süreçlerde çalışır; arayüze ve veritabanına dokunmaz.
"""
from __future__ import annotations

from dataclasses import dataclass

# ExtractError / sonuç nedenleri (files.reason)
ENCRYPTED = "encrypted"  # parola korumalı
CORRUPT = "corrupt"  # bozuk ya da beklenen biçimde değil
NO_TEXT = "no_text"  # metin katmanı yok (ör. taranmış PDF)
TOO_LARGE = "too_large"  # boyut sınırını aştı; yalnızca adı indekslendi
TRUNCATED = "truncated"  # karakter/hücre sınırına kadar okundu
TIMEOUT = "timeout"
LOCKED = "locked"  # başka bir uygulama kilitlemiş ya da erişim reddedildi
CLOUD_ONLY = "cloud_only"  # OneDrive: bilgisayarda değil, okunursa indirilir
BINARY = "binary"  # metin uzantılı ama ikili içerik
GONE = "gone"  # okunurken silindi
ERROR = "error"  # beklenmeyen hata

REASON_LABELS = {
    ENCRYPTED: "Parola korumalı",
    CORRUPT: "Bozuk ya da okunamayan dosya",
    NO_TEXT: "Metin yok (taranmış belge olabilir)",
    TOO_LARGE: "Boyut sınırını aşıyor; yalnızca adı aranır",
    TRUNCATED: "Sınıra kadar okundu",
    TIMEOUT: "Okuma süresi aşıldı",
    LOCKED: "Kilitli ya da erişim yok; yeniden denenecek",
    CLOUD_ONLY: "OneDrive'da; bilgisayarda değil, yalnızca adı aranır",
    BINARY: "Metin değil",
    GONE: "Okunurken silindi",
    ERROR: "Beklenmeyen hata",
}


@dataclass
class Limits:
    max_text_bytes: int = 20 * 1024 * 1024
    max_chars: int = 5_000_000
    # Kod ve veri dosyaları (JSON, XML, betik): büyükleri çoğunlukla üretilmiş çıktı ya da
    # paket içeriğidir; baştan bu kadarı yeter, indeks şişmez.
    code_max_chars: int = 1_000_000
    xlsx_max_cells: int = 200_000


@dataclass
class ExtractResult:
    text: str
    truncated: bool = False


class ExtractError(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


class TextBuilder:
    """Karakter sınırına kadar parça biriktirir."""

    def __init__(self, max_chars: int) -> None:
        self._parts: list[str] = []
        self._left = max_chars
        self.truncated = False

    @property
    def full(self) -> bool:
        return self._left <= 0

    def add(self, text: str) -> bool:
        """Ekler; sınır dolduysa False döner (çağıran okumayı bırakmalı)."""
        if self._left <= 0:
            self.truncated = True
            return False
        if len(text) > self._left:
            text = text[: self._left]
            self.truncated = True
        self._parts.append(text)
        self._left -= len(text)
        return self._left > 0

    def result(self) -> ExtractResult:
        return ExtractResult("".join(self._parts), self.truncated)


OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def check_office_zip(path: str) -> None:
    """Parola korumalı Office dosyaları ZIP değil, OLE kapsayıcıdır."""
    with open(path, "rb") as f:
        head = f.read(8)
    if head == OLE_MAGIC:
        raise ExtractError(ENCRYPTED)
    if not head.startswith(b"PK"):
        raise ExtractError(CORRUPT, "ZIP değil")
