"""Uydurma içerikli örnek dosyalar üretir: testler, --self-test ve performans betiği için.

Depo herkese açık olduğu için örnek belgeler burada kodla üretilir; gerçek belge eklenmez.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

_DOCX_CT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.document.main+xml"/></Types>'
)
_DOCX_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/officeDocument" Target="word/document.xml"/></Relationships>'
)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def write_docx(path: Path, paragraphs: list[str], table: list[list[str]] | None = None) -> Path:
    body = "".join(f"<w:p><w:r><w:t>{_esc(p)}</w:t></w:r></w:p>" for p in paragraphs)
    if table:
        rows = "".join(
            "<w:tr>"
            + "".join(f"<w:tc><w:p><w:r><w:t>{_esc(c)}</w:t></w:r></w:p></w:tc>" for c in row)
            + "</w:tr>"
            for row in table
        )
        body += f"<w:tbl>{rows}</w:tbl>"
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _DOCX_CT)
        z.writestr("_rels/.rels", _DOCX_RELS)
        z.writestr("word/document.xml", doc)
    return path


def write_xlsx(path: Path, sheets: dict[str, list[list]]) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for row in rows:
            ws.append(row)
    wb.save(path)
    return path


def write_pdf(path: Path, pages: list[str]) -> Path:
    """Metin katmanlı, en küçük geçerli PDF (yalnızca ASCII metin; Helvetica)."""
    objs: list[bytes] = []
    n_pages = len(pages)
    font_id = 3 + 2 * n_pages
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n_pages))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    for i, text in enumerate(pages):
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1")
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {4 + 2 * i} 0 R >>".encode()
        )
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))
    return path


def write_set(folder: Path) -> dict[str, Path]:
    """Her desteklenen türden bir örnek dosya (self-test ve testler)."""
    folder.mkdir(parents=True, exist_ok=True)
    files = {
        "txt": folder / "notlar.txt",
        "sql": folder / "prosedur.sql",
        "csv": folder / "musteriler.csv",
        "json": folder / "ayarlar.json",
        "xml": folder / "rapor.xml",
        "docx": folder / "Kredi Risk Raporu.docx",
        "xlsx": folder / "Bütçe 2026.xlsx",
        "pdf": folder / "sozlesme.pdf",
    }
    files["txt"].write_text("IŞIK projesinin toplantı notları\nİSTANBUL şubesi", encoding="utf-8")
    # Türkçe Windows'un eski kodlaması (BOM'suz cp1254)
    files["sql"].write_bytes(
        "-- Müşteri kredi limiti\nEXEC dbo.sp_KrediLimit @sube = 'Şişli'\n".encode("cp1254")
    )
    files["csv"].write_text("no;unvan;tutar\n1;Akdeniz Lojistik;125000\n", encoding="utf-8-sig")
    files["json"].write_text(
        '{"sunucu": {"ad": "rapor-db", "portlar": [1433, 1434]}, "aciklama": "Gölge kopya"}',
        encoding="utf-8",
    )
    files["xml"].write_text(
        '<?xml version="1.0"?><rapor donem="2026-Q1"><baslik>Çeyrek özeti</baslik></rapor>',
        encoding="utf-8",
    )
    write_docx(
        files["docx"],
        ["Kredi riski değerlendirmesi", "Müşterinin limiti 2,5 milyon TL olarak belirlendi."],
        table=[["Müşteri", "Limit"], ["Akdeniz Lojistik", "2.500.000"]],
    )
    write_xlsx(
        files["xlsx"],
        {"Ocak": [["Kalem", "Tutar"], ["Kira", 42000], ["Personel gideri", 315000.5]]},
    )
    write_pdf(files["pdf"], ["Hizmet sozlesmesi madde 1", "Fesih bildirimi otuz gun once yapilir"])
    return files
