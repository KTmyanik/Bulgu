"""Performans ölçümü: sentetik bir klasör üretir, indeksler, yeniden tarar ve arar.

    python tools/perf.py --files 250000 --dir D:\\perf-data
    python tools/perf.py --dir C:\\Users\\ben\\Documents --no-generate   (gerçek klasör)

İndeks geçici bir BULGU_HOME'a yazılır; gerçek indekse dokunulmaz. Sonuç markdown olarak
yazdırılır.
"""
from __future__ import annotations

import argparse
import os
import random
import shutil
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

WORDS = (
    "kredi limit müşteri risk değerlendirme rapor bütçe gider gelir şube İstanbul Ankara İzmir "
    "sözleşme fesih madde tarih tutar fatura ödeme vade faiz oran hesap bakiye işlem kayıt "
    "personel maaş prim yönetim kurul karar toplantı tutanak ışık çiçek göğüs öğrenci üzüm "
    "SELECT FROM WHERE JOIN GROUP ORDER INSERT UPDATE sp_Rapor dbo tablo kolon indeks veri "
    "analiz çeyrek yıllık aylık hedef gerçekleşen sapma uyum denetim mevzuat politika süreç"
).split()


def sentence(rng: random.Random, n: int) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(n))


def generate(folder: Path, count: int, seed: int = 7) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from bulgu import samples

    rng = random.Random(seed)
    per_dir = 400
    t0 = time.perf_counter()
    for i in range(count):
        d = folder / f"klasor{i // per_dir // 50:03d}" / f"alt{i // per_dir:05d}"
        if i % per_dir == 0:
            d.mkdir(parents=True, exist_ok=True)
        kind = rng.random()
        body = "\n".join(sentence(rng, rng.randint(8, 20)) for _ in range(rng.randint(10, 60)))
        if i % 9973 == 0:
            body += f"\nnadir_isaret_{i}"
        if kind < 0.35:
            (d / f"not_{i}.txt").write_text(body, encoding="utf-8")
        elif kind < 0.55:
            (d / f"sorgu_{i}.sql").write_text(body, encoding="cp1254", errors="replace")
        elif kind < 0.70:
            (d / f"liste_{i}.csv").write_text(body.replace(" ", ";"), encoding="utf-8")
        elif kind < 0.80:
            (d / f"ayar_{i}.json").write_text(
                '{"aciklama": "%s", "satirlar": ["%s"]}' % (sentence(rng, 10),
                                                         '", "'.join(body.splitlines()[:10])),
                encoding="utf-8",
            )
        elif kind < 0.90:
            (d / f"kod_{i}.py").write_text(body, encoding="utf-8")
        elif kind < 0.97:
            samples.write_docx(d / f"rapor_{i}.docx", body.splitlines())
        else:
            samples.write_xlsx(
                d / f"tablo_{i}.xlsx",
                {"Sayfa1": [line.split()[:6] for line in body.splitlines()[:30]]},
            )
        if i and i % 25000 == 0:
            print(f"  üretildi: {i:,} ({time.perf_counter() - t0:.0f} sn)", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", type=int, default=10000)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--no-generate", action="store_true")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--keep", action="store_true", help="üretilen klasörü silme")
    ap.add_argument("--index-dir", help="indeksi bu klasörde oluştur ve silme")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    folder = Path(args.dir)
    home = Path(args.index_dir) if args.index_dir else Path(tempfile.mkdtemp(prefix="bulgu-perf-"))
    os.environ["BULGU_HOME"] = str(home)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from bulgu import config, paths
    from bulgu.index import db
    from bulgu.index import repository as repo
    from bulgu.indexer import Indexer
    from bulgu.search import search

    if not args.no_generate:
        if folder.exists():
            shutil.rmtree(folder)
        t = time.perf_counter()
        print(f"{args.files:,} dosya üretiliyor…", flush=True)
        generate(folder, args.files)
        print(f"  {time.perf_counter() - t:.0f} sn", flush=True)

    conn = db.connect(paths.db_path())
    repo.add_root(conn, str(folder))
    repo.set_excludes(conn, config.DEFAULT_EXCLUDES)
    s = config.load(conn)
    s.workers = args.workers
    s.pause_on_battery = s.pause_on_fullscreen = False
    s.min_free_gb = 0
    config.save(conn, s)

    def progress(p):
        if p.phase == "indeksleme" and p.done and p.done % 5000 == 0:
            print(f"  {p.done:,}/{p.total:,}", flush=True)

    ix = Indexer(paths.db_path(), s, progress=progress)
    t = time.perf_counter()
    first = ix.run_full(threading.Event())
    t_first = time.perf_counter() - t
    t = time.perf_counter()
    second = ix.run_full(threading.Event())
    t_second = time.perf_counter() - t
    ix.close()

    size = sum(f.stat().st_size for f in paths.db_files() if f.exists())
    data = conn.execute("SELECT COALESCE(SUM(size), 0) FROM files").fetchone()[0]
    queries = ["kredi limit", "ışık", "IŞIK", '"risk değerlendirme"', "sp_Rapor",
               "nadir_isaret_9973", "bütçe tür:excel", "müşteri -fatura", "klasör:alt00010 rapor",
               "ad:rapor_1", "zzzyokboyle"]
    rows = []
    for q in queries:
        times = []
        for _ in range(5):
            r = search(conn, q, limit=100, snippets_for=30)
            times.append(r.elapsed_ms)
        rows.append((q, len(r.hits), statistics.median(times)))
    st = repo.stats(conn)
    conn.close()

    print()
    print(f"| Ölçüm | Değer |\n|---|---|")
    print(f"| Dosya | {first.scanned:,} ({data / 1024**2:,.0f} MB) |")
    print(f"| İlk indeksleme ({args.workers} işçi) | {t_first:,.0f} sn "
          f"({first.scanned / max(t_first, 0.001):,.0f} dosya/sn) |")
    print(f"| Değişiklik yokken tarama | {t_second:,.1f} sn |")
    print(f"| İndeks boyutu | {size / 1024**2:,.0f} MB |")
    print(f"| Okunamayan | {st.failed:,} |")
    print()
    print("| Sorgu | Sonuç | Süre (medyan) |\n|---|---|---|")
    for q, n, ms in rows:
        print(f"| `{q}` | {n} | {ms:,.0f} ms |")
    assert second.indexed == 0, "ikinci taramada yeniden indeksleme olmamalı"
    if not args.index_dir:
        shutil.rmtree(home, ignore_errors=True)
    if not args.no_generate and not args.keep:
        shutil.rmtree(folder, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
