import pytest

from bulgu import samples
from bulgu.extract import base, registry
from bulgu.extract.base import ExtractError, Limits
from bulgu.extract.plaintext import decode_bytes


@pytest.fixture
def files(tmp_path):
    return samples.write_set(tmp_path / "ornek")


def _text(path, limits=None):
    return registry.extract(str(path), limits or Limits()).text


def test_txt_utf8(files):
    assert "IŞIK projesinin" in _text(files["txt"])


def test_sql_cp1254(files):
    text = _text(files["sql"])
    assert "Müşteri kredi limiti" in text
    assert "Şişli" in text


def test_csv_bom(files):
    assert _text(files["csv"]).startswith("no;unvan")


def test_json_paths(files):
    text = _text(files["json"])
    assert "sunucu.ad: rapor-db" in text
    assert "sunucu.portlar[1]: 1434" in text
    assert "aciklama: Gölge kopya" in text


def test_xml(files):
    text = _text(files["xml"])
    assert "baslik: Çeyrek özeti" in text
    assert "donem=2026-Q1" in text


def test_docx_paragraphs_and_table(files):
    text = _text(files["docx"])
    assert "Kredi riski değerlendirmesi" in text
    assert "Akdeniz Lojistik | 2.500.000" in text


def test_xlsx_cells_with_location(files):
    text = _text(files["xlsx"])
    assert "Ocak!A2: Kira | B2: 42000" in text
    assert "B3: 315000.5" in text


def test_pdf_pages(files):
    text = _text(files["pdf"])
    assert "[s.1]" in text and "[s.2]" in text
    assert "Fesih bildirimi" in text


def test_pdf_without_text(tmp_path):
    p = samples.write_pdf(tmp_path / "bos.pdf", [""])
    with pytest.raises(ExtractError) as e:
        _text(p)
    assert e.value.reason == base.NO_TEXT


def test_encrypted_pdf(tmp_path):
    from pypdf import PdfReader, PdfWriter

    src = samples.write_pdf(tmp_path / "a.pdf", ["gizli metin"])
    w = PdfWriter()
    for page in PdfReader(src).pages:
        w.add_page(page)
    w.encrypt(user_password="parola", owner_password="sahip", algorithm="RC4-128")
    out = tmp_path / "sifreli.pdf"
    with open(out, "wb") as f:
        w.write(f)
    with pytest.raises(ExtractError) as e:
        _text(out)
    assert e.value.reason == base.ENCRYPTED


def test_owner_only_encrypted_pdf_is_read(tmp_path):
    from pypdf import PdfReader, PdfWriter

    src = samples.write_pdf(tmp_path / "a.pdf", ["acik metin"])
    w = PdfWriter()
    for page in PdfReader(src).pages:
        w.add_page(page)
    w.encrypt(user_password="", owner_password="sahip", algorithm="RC4-128")
    out = tmp_path / "sahip.pdf"
    with open(out, "wb") as f:
        w.write(f)
    assert "acik metin" in _text(out)


@pytest.mark.parametrize("ext", ["docx", "xlsx"])
def test_encrypted_office(tmp_path, ext):
    p = tmp_path / f"sifreli.{ext}"
    p.write_bytes(base.OLE_MAGIC + b"\x00" * 600)
    with pytest.raises(ExtractError) as e:
        _text(p)
    assert e.value.reason == base.ENCRYPTED


@pytest.mark.parametrize("ext", ["docx", "xlsx", "pdf"])
def test_corrupt(tmp_path, ext):
    p = tmp_path / f"bozuk.{ext}"
    p.write_bytes(b"PK\x03\x04 bu bir zip degil" if ext != "pdf" else b"%PDF-1.4 bozuk")
    with pytest.raises(ExtractError) as e:
        _text(p)
    assert e.value.reason in (base.CORRUPT, base.NO_TEXT)


def test_binary_with_text_extension(tmp_path):
    p = tmp_path / "ikili.txt"
    p.write_bytes(b"MZ\x90\x00\x03\x00\x00\x00" * 100)
    with pytest.raises(ExtractError) as e:
        _text(p)
    assert e.value.reason == base.BINARY


def test_utf16_without_bom():
    assert decode_bytes("kredi limiti".encode("utf-16-le")) == "kredi limiti"


def test_char_limit_truncates(tmp_path):
    p = tmp_path / "uzun.log"
    p.write_text("a" * 1000, encoding="utf-8")
    res = registry.extract(str(p), Limits(max_chars=100))
    assert len(res.text) == 100 and res.truncated


def test_xlsx_cell_limit(tmp_path):
    p = samples.write_xlsx(tmp_path / "b.xlsx", {"S": [[i, i] for i in range(100)]})
    res = registry.extract(str(p), Limits(xlsx_max_cells=10))
    assert res.truncated
    assert "S!A20" not in res.text


def test_supported():
    assert registry.is_supported("Rapor.PDF")
    assert not registry.is_supported("resim.png")
    assert not registry.is_supported(".gitignore")


def test_code_and_data_files_are_capped(tmp_path):
    py = tmp_path / "uretilmis.py"
    py.write_text("x = 1\n" * 1000, encoding="utf-8")
    js = tmp_path / "veri.json"
    js.write_text('{"a": "' + "b" * 5000 + '"}', encoding="utf-8")
    txt = tmp_path / "not.txt"
    txt.write_text("x = 1\n" * 1000, encoding="utf-8")
    lim = Limits(code_max_chars=100)
    r = registry.extract(str(py), lim)
    assert r.truncated and len(r.text) <= 100
    assert registry.extract(str(js), lim).truncated
    assert not registry.extract(str(txt), lim).truncated  # düz metin sınırlanmaz
