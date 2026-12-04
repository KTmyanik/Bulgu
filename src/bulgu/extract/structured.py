"""JSON ve XML: yapıyı "yol: değer" satırlarına çevirir. Bozuksa düz metin olarak okunur."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET

from . import plaintext
from .base import ExtractResult, Limits, TextBuilder


def extract_json(path: str, limits: Limits) -> ExtractResult:
    text, truncated = plaintext.read_text(path, limits)
    if truncated:
        return ExtractResult(text, True)  # kesik JSON ayrıştırılamaz
    try:
        data = json.loads(text)
    except ValueError:
        return ExtractResult(text, False)
    out = TextBuilder(limits.max_chars)
    _walk_json(data, "", out)
    return out.result()


def _walk_json(node, prefix: str, out: TextBuilder) -> None:
    stack = [(prefix, node)]
    while stack and not out.full:
        key, value = stack.pop()
        if isinstance(value, dict):
            for k, v in reversed(list(value.items())):
                stack.append((f"{key}.{k}" if key else str(k), v))
        elif isinstance(value, list):
            for i in range(len(value) - 1, -1, -1):
                stack.append((f"{key}[{i}]", value[i]))
        elif value is not None:
            out.add(f"{key}: {value}\n" if key else f"{value}\n")


def extract_xml(path: str, limits: Limits) -> ExtractResult:
    out = TextBuilder(limits.max_chars)
    try:
        # Dış varlıklar çözülmez (expat varsayılanı); iterparse belleği şişirmez.
        for _event, elem in ET.iterparse(path, events=("end",)):
            tag = elem.tag.rsplit("}", 1)[-1]
            parts = [f"{k.rsplit('}', 1)[-1]}={v}" for k, v in elem.attrib.items()]
            if elem.text and elem.text.strip():
                parts.append(elem.text.strip())
            if parts and not out.add(f"{tag}: {' '.join(parts)}\n"):
                break
            elem.clear()
    except ET.ParseError:
        text, truncated = plaintext.read_text(path, limits)
        return ExtractResult(text, truncated)
    return out.result()
