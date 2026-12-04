"""Komut satırı: indeksleme ve aramayı arayüz olmadan denemek için.

    python -m bulgu klasor-ekle "D:\\Belgeler"
    python -m bulgu indeksle
    python -m bulgu ara "kredi limit tür:pdf"
    python -m bulgu durum
    python -m bulgu sorunlu
"""
from __future__ import annotations

import argparse
import sys
import threading

from . import config, paths
from .extract.base import REASON_LABELS
from .index import db
from .index import repository as repo

COMMANDS = {"klasor-ekle", "klasor-sil", "klasorler", "indeksle", "ara", "durum", "sorunlu"}


def _out(text: str = "") -> None:
    sys.stdout.write(text + "\n")


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="bulgu")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("klasor-ekle")
    a.add_argument("yol")
    a = sub.add_parser("klasor-sil")
    a.add_argument("yol")
    sub.add_parser("klasorler")
    a = sub.add_parser("indeksle")
    a.add_argument("--ag", action="store_true", help="ağ paylaşımlarını da şimdi tara")
    a.add_argument("--isci", type=int, help="işçi süreç sayısı")
    a = sub.add_parser("ara")
    a.add_argument("sorgu", nargs="+")
    a.add_argument("-n", type=int, default=20)
    sub.add_parser("durum")
    sub.add_parser("sorunlu")
    args = p.parse_args(argv)

    conn = db.connect(paths.db_path())
    try:
        if args.cmd == "klasor-ekle":
            import os

            path = os.path.abspath(args.yol)
            repo.add_root(conn, path)
            _out(f"Eklendi: {path}")
        elif args.cmd == "klasor-sil":
            for r in repo.list_roots(conn):
                if r.path.lower() == args.yol.lower():
                    repo.remove_root(conn, r.id)
                    _out(f"Silindi: {r.path}")
        elif args.cmd == "klasorler":
            for r in repo.list_roots(conn):
                _out(f"{'✓' if r.enabled else '–'} {r.path}  (son tarama: {r.last_scan or '-'})")
        elif args.cmd == "indeksle":
            return _index(conn, args)
        elif args.cmd == "ara":
            return _search(conn, " ".join(args.sorgu), args.n)
        elif args.cmd == "durum":
            s = repo.stats(conn)
            _out(f"{s.total} dosya: {s.indexed} indekslendi, {s.partial} kısmi, "
                 f"{s.failed} okunamadı, {s.skipped} atlandı, {s.pending} bekliyor")
            _out("Türler: " + ", ".join(f"{e} {n}" for e, n in s.by_ext))
            _out(f"Son tarama: {s.last_scan or '-'}")
            size = sum(f.stat().st_size for f in paths.db_files() if f.exists())
            _out(f"İndeks boyutu: {size / 1024 / 1024:.1f} MB ({paths.db_path()})")
        elif args.cmd == "sorunlu":
            for path, status, reason in repo.problem_files(conn):
                _out(f"[{REASON_LABELS.get(reason, reason or status)}] {path}")
    finally:
        conn.close()
    return 0


def _index(conn, args) -> int:
    from .indexer import Indexer, Progress

    settings = config.load(conn)
    if args.isci:
        settings.workers = args.isci
    if not repo.list_roots(conn):
        _out("Önce klasör ekleyin: bulgu klasor-ekle <yol>")
        return 1
    last = [""]

    def progress(p: Progress) -> None:
        line = f"{p.phase}: {p.done}/{p.total or '?'} {p.message}".strip()
        if line != last[0]:
            last[0] = line
            sys.stdout.write("\r" + line[:110].ljust(110))
            sys.stdout.flush()

    ix = Indexer(paths.db_path(), settings, progress=progress)
    try:
        s = ix.run_full(threading.Event(), force_network=args.ag)
    except KeyboardInterrupt:
        _out("\nDurduruldu; bir sonraki çalıştırmada kaldığı yerden devam eder.")
        return 130
    finally:
        ix.close()
    _out("")
    _out(f"{s.scanned} dosya tarandı, {s.indexed} indekslendi, {s.unchanged} değişmemiş, "
         f"{s.moved} taşınmış, {s.deleted} silinmiş, {s.failed} okunamadı, {s.skipped} atlandı "
         f"({s.seconds:.1f} sn)")
    for r in s.roots_unavailable:
        _out(f"Erişilemedi: {r}")
    return 0


def _search(conn, query: str, n: int) -> int:
    from .search import search

    res = search(conn, query, limit=n)
    if res.error:
        _out(res.error)
        return 1
    for note in res.notes:
        _out(note)
    for h in res.hits:
        _out(f"{h.name}  [{h.modified:%d.%m.%Y}]  {h.path}")
        for sn in h.snippets:
            text = sn.text
            for s, e in reversed(sn.spans):
                text = text[:s] + "«" + text[s:e] + "»" + text[e:]
            _out(f"    {'(' + sn.location + ') ' if sn.location else ''}{text}")
    more = " (daha fazlası var)" if res.truncated else ""
    _out(f"{len(res.hits)} sonuç{more}, {res.elapsed_ms:.0f} ms")
    return 0
