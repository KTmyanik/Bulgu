"""Arama için metin normalleştirme.

İndekse giren metin ve kullanıcının yazdığı sorgu aynı işlemden geçer:

1. Türkçe kurallarla küçük harf (I→ı, İ→i), sonra
2. ASCII katlama (ç→c, ğ→g, ı→i, ö→o, ş→s, ü→u ve yaygın aksanlı Latin harfleri).

Böylece "IŞIK", "ışık" ve "isik" aynı metne dönüşür.

**Uzunluk korunur:** her karakter tam olarak bir karaktere dönüşür. Normalleştirilmiş metinde
bulunan eşleşmenin konumu, orijinal metinde de aynı konumdur; sonuçlardaki vurgulu parçalar
bu sayede orijinal yazımla gösterilebilir.
"""
from __future__ import annotations

# Türkçe büyük harfler önce, kendi küçük harflerine değil doğrudan katlanmış hallerine gider.
_PAIRS = {
    "I": "i", "İ": "i", "ı": "i",
    "Ç": "c", "ç": "c", "Ğ": "g", "ğ": "g", "Ö": "o", "ö": "o",
    "Ş": "s", "ş": "s", "Ü": "u", "ü": "u",
    "Â": "a", "â": "a", "Î": "i", "î": "i", "Û": "u", "û": "u",
}
# Diğer yaygın aksanlı Latin harfleri (Latin-1 ve Latin Extended-A'nın bir kısmı).
_ACCENTED = {
    "a": "àáãäåā", "A": "ÀÁÃÄÅĀ", "e": "èéêëēė", "E": "ÈÉÊËĒĖ",
    "i": "ìíïī", "I": "ÌÍÏĪ", "o": "òóôõøō", "O": "ÒÓÔÕØŌ",
    "u": "ùúūů", "U": "ÙÚŪŮ", "n": "ñ", "N": "Ñ", "y": "ýÿ", "Y": "Ý",
    "s": "śš", "S": "ŚŠ", "z": "źżž", "Z": "ŹŻŽ", "c": "ć", "C": "Ć",
}
for _plain, _chars in _ACCENTED.items():
    for _ch in _chars:
        _PAIRS[_ch] = _plain.lower()

_TABLE = str.maketrans(_PAIRS)


def normalize(text: str) -> str:
    """Aramaya uygun biçim. Dönen metin her zaman girdiyle aynı uzunluktadır."""
    out = text.translate(_TABLE).lower()
    if len(out) == len(text):
        return out
    # Nadir: lower() bazı karakterleri iki karaktere açar. Onları olduğu gibi bırak.
    return "".join(c if len(c.lower()) != 1 else c.lower() for c in text.translate(_TABLE))


def lower_tr(text: str) -> str:
    """Türkçe kurallarla küçük harf (gösterim için; katlama yapmaz)."""
    return text.replace("I", "ı").replace("İ", "i").lower()
