"""DOCX: word/document.xml ile üst/alt bilgi ve dipnotlardan paragraflar (ek bağımlılık yok)."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile

from .base import CORRUPT, ExtractError, ExtractResult, Limits, TextBuilder, check_office_zip

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_PARTS = re.compile(r"word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")


def extract(path: str, limits: Limits) -> ExtractResult:
    check_office_zip(path)
    out = TextBuilder(limits.max_chars)
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if _PARTS.match(n)]
            # Ana belge önce gelsin.
            names.sort(key=lambda n: (n != "word/document.xml", n))
            if "word/document.xml" not in names:
                raise ExtractError(CORRUPT, "word/document.xml yok")
            for name in names:
                with z.open(name) as f:
                    if not _read_part(f, out):
                        break
    except ExtractError:
        raise
    except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError) as exc:
        if isinstance(exc, PermissionError):
            raise
        raise ExtractError(CORRUPT, str(exc)) from exc
    return out.result()


def _read_part(f, out: TextBuilder) -> bool:
    """Paragraflar satır satır; tablo satırları "hücre | hücre" biçiminde tek satır."""
    run: list[str] = []  # içinde bulunulan paragrafın parçaları
    cells: list[list[str]] = []  # açık hücrelerin paragrafları (iç içe tablolar için yığın)
    rows: list[list[str]] = []  # açık tablo satırlarının hücreleri
    for event, elem in ET.iterparse(f, events=("start", "end")):
        tag = elem.tag
        if event == "start":
            if tag == _W + "tr":
                rows.append([])
            elif tag == _W + "tc":
                cells.append([])
            continue
        if tag == _W + "t" and elem.text:
            run.append(elem.text)
        elif tag == _W + "tab":
            run.append("\t")
        elif tag in (_W + "br", _W + "cr"):
            run.append(" ")
        elif tag == _W + "p":
            line = "".join(run).strip()
            run.clear()
            if line:
                if cells:
                    cells[-1].append(line)
                elif not out.add(line + "\n"):
                    return False
            elem.clear()
        elif tag == _W + "tc" and cells:
            text = " ".join(cells.pop())
            if rows:
                rows[-1].append(text)
        elif tag == _W + "tr" and rows:
            line = " | ".join(c for c in rows.pop() if c)
            if line:
                if cells:  # iç içe tablo: dış hücrenin metnine eklenir
                    cells[-1].append(line)
                elif not out.add(line + "\n"):
                    return False
            elem.clear()
    return True
