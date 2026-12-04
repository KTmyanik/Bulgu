import pytest

from bulgu.normalize import lower_tr, normalize


@pytest.mark.parametrize(
    "a, b",
    [
        ("IŞIK", "ışık"),
        ("ışık", "isik"),
        ("İSTANBUL", "istanbul"),
        ("ÇĞÖŞÜ", "cgosu"),
        ("Değerlendirmesi", "degerlendirmesi"),
        ("sp_KrediLimit", "sp_kredilimit"),
        ("Café Münih", "cafe munih"),
    ],
)
def test_equivalent_forms(a, b):
    assert normalize(a) == normalize(b)


def test_length_is_preserved_for_all_bmp_letters():
    text = "".join(chr(c) for c in range(0x20, 0x3000) if not (0xD800 <= c <= 0xDFFF))
    assert len(normalize(text)) == len(text)


def test_length_preserved_mixed():
    text = "İİİ ß ǅ ﬁ IŞIK ŉ"
    assert len(normalize(text)) == len(text)


def test_lower_tr():
    assert lower_tr("IŞIK İzmir") == "ışık izmir"
