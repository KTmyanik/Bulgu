"""Arama: sorgu dili, FTS sorgusu, sıralama ve vurgulu parçalar (docs/MIMARI.md §8).

Sorgu dili:
    kredi limit          ikisini de içeren dosyalar (ad ya da içerik)
    "risk değerlendirme"  tam ifade
    kredi -taslak        "taslak" geçmeyenler
    tür:pdf  tür:excel,word
    klasör:Raporlar      yolunda "Raporlar" geçenler
    ad:bütçe             yalnızca dosya adında
"""
from __future__ import annotations

import codecs
import math
import re
import sqlite3
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime

from .extract.registry import SUPPORTED_EXTS, TYPE_GROUPS
from .index import repository as repo
from .normalize import normalize

MIN_TERM = 3  # trigram indeksi 3 karakterden kısa terimleri arayamaz
_TOKEN = re.compile(r'(-?)(?:(\w+):)?("([^"]*)"?|\S+)')
_TYPE_KEYS = {"tür", "tur", "type", "tip"}
_FOLDER_KEYS = {"klasör", "klasor", "folder", "yol"}
_NAME_KEYS = {"ad", "isim", "name"}
_PAGE = re.compile(r"\[s\.(\d+)\]")


@dataclass
class Query:
    terms: list[str] = field(default_factory=list)  # normalleştirilmiş, içerik veya ad
    name_terms: list[str] = field(default_factory=list)
    negative: list[str] = field(default_factory=list)
    exts: set[str] = field(default_factory=set)
    folders: list[str] = field(default_factory=list)
    unknown_types: list[str] = field(default_factory=list)

    @property
    def highlight_terms(self) -> list[str]:
        return [t for t in self.terms + self.name_terms if t]

    @property
    def empty(self) -> bool:
        return not (self.terms or self.name_terms or self.exts or self.folders)


def parse(text: str) -> Query:
    q = Query()
    for m in _TOKEN.finditer(text):
        neg, key, raw, quoted = m.group(1), m.group(2), m.group(3), m.group(4)
        value = quoted if quoted is not None else raw
        key_n = normalize(key) if key else None
        if key and key.lower() in _TYPE_KEYS | {normalize(k) for k in _TYPE_KEYS}:
            for part in value.split(","):
                p = normalize(part.strip().lstrip("."))
                if not p:
                    continue
                if p in TYPE_GROUPS:
                    q.exts.update(TYPE_GROUPS[p])
                elif p in SUPPORTED_EXTS:
                    q.exts.add(p)
                else:
                    q.unknown_types.append(part)
            continue
        if key_n in {normalize(k) for k in _FOLDER_KEYS}:
            if value.strip():
                q.folders.append(normalize(value.strip()))
            continue
        if key_n in {normalize(k) for k in _NAME_KEYS}:
            if value.strip():
                q.name_terms.append(normalize(value.strip()))
            continue
        if key:  # tanınmayan anahtar ("http:" gibi): olduğu gibi terim say
            value = m.group(0).lstrip("-")
        value = value.strip()
        if not value:
            continue
        (q.negative if neg else q.terms).append(normalize(value))
    return q


def _fts_phrase(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def fts_expression(q: Query) -> str | None:
    """FTS5 MATCH ifadesi; indeksten aranabilecek terim yoksa None."""
    parts = [_fts_phrase(t) for t in q.terms if len(t) >= MIN_TERM]
    parts += [f"name : {_fts_phrase(t)}" for t in q.name_terms if len(t) >= MIN_TERM]
    if not parts:
        return None
    expr = " AND ".join(parts)
    neg = [_fts_phrase(t) for t in q.negative if len(t) >= MIN_TERM]
    if neg:
        expr = f"({expr}) NOT ({' OR '.join(neg)})"
    return expr


@dataclass
class Snippet:
    text: str
    spans: list[tuple[int, int]]  # vurgulanacak aralıklar (text içinde)
    location: str = ""  # "s.4" gibi


@dataclass
class Hit:
    id: int
    path: str
    name: str
    ext: str
    size: int
    modified: datetime
    status: str
    reason: str | None
    score: float
    name_spans: list[tuple[int, int]] = field(default_factory=list)
    snippets: list[Snippet] = field(default_factory=list)


@dataclass
class Response:
    hits: list[Hit]
    query: Query
    error: str | None = None
    notes: list[str] = field(default_factory=list)
    truncated: bool = False  # daha fazla sonuç var
    elapsed_ms: float = 0.0


def search(
    conn: sqlite3.Connection,
    text: str,
    *,
    limit: int = 100,
    exts: set[str] | None = None,
    snippets_for: int = 30,
) -> Response:
    """`exts`: arayüzdeki tür filtresi (sorgudaki tür: ile kesişir)."""
    started = time.perf_counter()
    q = parse(text)
    notes = []
    if q.unknown_types:
        notes.append("Bilinmeyen tür: " + ", ".join(q.unknown_types))
    if exts:
        q.exts = (q.exts & exts) if q.exts else set(exts)
        if not q.exts:
            return Response([], q, notes=notes)
    if q.empty:
        return Response([], q, notes=notes)
    short = [t for t in q.terms + q.name_terms if len(t) < MIN_TERM]
    expr = fts_expression(q)
    if expr is None and short:
        return Response([], q, error=f"Aranacak sözcük en az {MIN_TERM} karakter olmalı.",
                        notes=notes)

    post_filter = bool(short or q.folders or [t for t in q.negative if len(t) < MIN_TERM])
    fetch = limit + 1 if not (post_filter or q.exts) else max(limit * 20, 5000)
    cols = "f.id, f.path, f.name, f.ext, f.size, f.mtime_ns, f.status, f.reason"
    ext_sql, ext_params = "", []
    if q.exts:
        ext_sql = f" AND f.ext IN ({','.join('?' * len(q.exts))})"
        ext_params = sorted(q.exts)
    broad = False
    try:
        if expr is None:  # yalnızca tür/klasör filtresi: en yeni dosyalar
            sql = f"SELECT {cols}, 0 FROM files f WHERE 1{ext_sql} ORDER BY f.mtime_ns DESC LIMIT ?"
            rows = conn.execute(sql, ext_params + [fetch]).fetchall()
        else:
            # bm25 bütün eşleşmeler için hesaplanır; on binlerce eşleşmede yarım saniyeyi aşar.
            # Önce ucuz bir yoklama: eşleşme çok fazlaysa puanlama atlanır.
            probe = conn.execute(
                "SELECT count(*) FROM (SELECT rowid FROM fts WHERE fts MATCH ? LIMIT ?)",
                (expr, BROAD),
            ).fetchone()[0]
            broad = probe >= BROAD
            if not broad:
                sql = (
                    f"SELECT {cols}, m.rank FROM (SELECT rowid, rank FROM fts WHERE fts MATCH ? "
                    f"ORDER BY rank LIMIT ?) m JOIN files f ON f.id = m.rowid WHERE 1{ext_sql}"
                )
                rows = conn.execute(sql, [expr, fetch] + ext_params).fetchall()
            else:
                rows = _broad_rows(conn, q, expr, cols, ext_sql, ext_params, fetch)
    except sqlite3.OperationalError as exc:
        return Response([], q, error=f"Sorgu çalıştırılamadı: {exc}", notes=notes)
    if broad:
        notes.append("Çok fazla eşleşme: adında geçenler ve en yeni dosyalar gösteriliyor. "
                     "Daraltmak için sözcük ya da tür:/klasör: ekleyin.")

    now = time.time()
    hits: list[Hit] = []
    for r in rows:
        path_n = normalize(r[1])
        if q.folders and not all(f in path_n for f in q.folders):
            continue
        rank = r[8] or 0.0
        age_days = max(0.0, (now - r[5] / 1e9) / 86400)
        recency = math.exp(-age_days / 365)
        if broad:  # r[8]: adında geçiyorsa 1
            score = rank + recency
        elif expr is not None:
            score = (-rank) * (1 + 0.3 * recency)
        else:
            score = recency
        hits.append(Hit(r[0], r[1], r[2], r[3], r[4], datetime.fromtimestamp(r[5] / 1e9),
                        r[6], r[7], score))

    if post_filter and (short or q.negative):
        hits = _post_filter(conn, hits, short, [t for t in q.negative if len(t) < MIN_TERM],
                            limit)
    hits.sort(key=lambda h: h.score, reverse=True)
    truncated = len(hits) > limit
    hits = hits[:limit]
    terms = q.highlight_terms
    for i, h in enumerate(hits):
        h.name_spans = find_spans(normalize(h.name), terms)
        if i < snippets_for:
            fill_snippets(conn, h, terms)
    return Response(hits, q, notes=notes, truncated=truncated,
                    elapsed_ms=(time.perf_counter() - started) * 1000)


BROAD = 5000  # bundan çok eşleşmede alaka puanı hesaplanmaz
BROAD_FETCH = 3000


def _broad_rows(conn, q: Query, expr: str, cols: str, ext_sql: str, ext_params: list,
                fetch: int) -> list:
    """Çok geniş sorgu: adında geçenler (puanlı) + en son indekslenen eşleşmeler."""
    seen: set[int] = set()
    rows = []
    name_expr = f"name : ({expr})" if " NOT " not in expr else None
    if name_expr:
        try:
            for r in conn.execute(
                f"SELECT {cols}, 1 FROM (SELECT rowid FROM fts WHERE fts MATCH ? LIMIT 500) m "
                f"JOIN files f ON f.id = m.rowid WHERE 1{ext_sql}",
                [name_expr] + ext_params,
            ):
                seen.add(r[0])
                rows.append(r)
        except sqlite3.OperationalError:
            pass
    for r in conn.execute(
        f"SELECT {cols}, 0 FROM fts JOIN files f ON f.id = fts.rowid "
        f"WHERE fts MATCH ?{ext_sql} ORDER BY fts.rowid DESC LIMIT ?",
        [expr] + ext_params + [max(fetch, BROAD_FETCH)],
    ):
        if r[0] not in seen:
            rows.append(r)
    return rows


def _post_filter(conn, hits: list[Hit], short: list[str], short_neg: list[str],
                 limit: int) -> list[Hit]:
    """Kısa terimler (ör. "KK") indeksten aranamaz; aday sonuçların metninde kontrol edilir."""
    kept = []
    for h in hits:
        body = normalize((repo.get_text(conn, h.id) or "") + "\n" + h.name)
        if all(t in body for t in short) and not any(t in body for t in short_neg):
            kept.append(h)
            if len(kept) > limit * 3:
                break
    return kept


def find_spans(norm_text: str, terms: list[str], limit: int = 50) -> list[tuple[int, int]]:
    spans = []
    for t in terms:
        if not t:
            continue
        start = 0
        while len(spans) < limit:
            i = norm_text.find(t, start)
            if i < 0:
                break
            spans.append((i, i + len(t)))
            start = i + len(t)
    return _merge(spans)


def _merge(spans):
    spans = sorted(spans)
    out: list[tuple[int, int]] = []
    for s, e in spans:
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


_CHUNK = 256 * 1024  # açılan metin parçası (bayt)
_OVERLAP = 2000  # parçalar arasında taşınan karakter (sınırdaki eşleşmeler kaybolmasın)


def _iter_text(blob: bytes):
    """Sıkıştırılmış metni parça parça açar: büyük belgede ilk eşleşmeler bulununca durulur."""
    d = zlib.decompressobj()
    dec = codecs.getincrementaldecoder("utf-8")("replace")
    data = blob
    while data:
        out = d.decompress(data, _CHUNK)
        data = d.unconsumed_tail
        text = dec.decode(out)
        if text:
            yield text
    rest = dec.decode(d.flush(), final=True)
    if rest:
        yield rest


def fill_snippets(conn, hit: Hit, terms: list[str], max_snippets: int = 3,
                  width: int = 220) -> None:
    if not terms:
        return
    row = conn.execute("SELECT text_z FROM contents WHERE file_id = ?", (hit.id,)).fetchone()
    if not row:
        return
    carry, base, last_page = "", 0, ""
    used_lines: set[int] = set()
    for chunk in _iter_text(row[0]):
        text = carry + chunk
        wbase = base - len(carry)  # pencerenin belgedeki başlangıcı
        norm = normalize(text)  # uzunluk korunur: konumlar orijinal metinde de geçerli
        for s, e in find_spans(norm, terms, limit=200):
            line_start = text.rfind("\n", 0, s) + 1
            if wbase + line_start in used_lines:
                continue
            line_end = text.find("\n", e)
            line_end = len(text) if line_end < 0 else line_end
            a, b = line_start, line_end
            if b - a > width:  # uzun satır: eşleşmenin çevresi
                a = max(line_start, s - width // 2)
                b = min(line_end, a + width)
            seg = text[a:b]
            prefix = "…" if a > line_start or (line_start == 0 and wbase > 0) else ""
            suffix = "…" if b < line_end else ""
            lead = len(seg) - len(seg.lstrip())  # baştaki boşluklar atılınca kayma
            stripped = seg.strip()
            seg_spans = [
                (max(x - lead, 0) + len(prefix), min(y - lead, len(stripped)) + len(prefix))
                for x, y in find_spans(norm[a:b], terms)
                if y - lead > 0 and x - lead < len(stripped)
            ]
            location = ""
            if hit.ext == "pdf":
                pages = _PAGE.findall(text, 0, s)
                page = pages[-1] if pages else last_page
                location = f"s.{page}" if page else ""
            hit.snippets.append(Snippet(prefix + stripped + suffix, seg_spans, location))
            used_lines.add(wbase + line_start)
            if len(hit.snippets) >= max_snippets:
                return
        if hit.ext == "pdf":
            pages = _PAGE.findall(text)
            if pages:
                last_page = pages[-1]
        carry = text[-_OVERLAP:]
        base += len(chunk)
