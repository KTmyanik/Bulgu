"""XLSX/XLSM: openpyxl salt-okunur modda. Her dolu satır bir metin satırı olur:

    Ocak!A5: Akdeniz Lojistik | B5: 125000 | C5: 2026-01-31

Formül değil, kayıtlı değer okunur. Hücre sınırı aşılırsa okuma kesilir.
"""
from __future__ import annotations

import datetime as dt
import warnings
import zipfile

from .base import CORRUPT, ExtractError, ExtractResult, Limits, TextBuilder, check_office_zip


def _fmt(value) -> str:
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat(" ")
    return str(value).strip()


def extract(path: str, limits: Limits) -> ExtractResult:
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    check_office_zip(path)
    out = TextBuilder(limits.max_chars)
    cells = 0
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # "Data Validation extension" vb. uyarılar
            wb = load_workbook(path, read_only=True, data_only=True)
        try:
            for ws in wb.worksheets:
                if not out.add(f"[{ws.title}]\n"):
                    break
                for row in ws.iter_rows():
                    parts = []
                    for cell in row:
                        value = getattr(cell, "value", None)
                        if value is None or value == "":
                            continue
                        cells += 1
                        text = _fmt(value)
                        if text:
                            ref = f"{get_column_letter(cell.column)}{cell.row}"
                            parts.append(f"{ref}: {text}")
                    if parts and not out.add(f"{ws.title}!{' | '.join(parts)}\n"):
                        break
                    if cells >= limits.xlsx_max_cells:
                        out.truncated = True
                        break
                if out.full or cells >= limits.xlsx_max_cells:
                    break
        finally:
            wb.close()
    except ExtractError:
        raise
    except PermissionError:
        raise
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, OSError) as exc:
        raise ExtractError(CORRUPT, str(exc)) from exc
    return out.result()
