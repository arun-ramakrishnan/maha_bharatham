#!/usr/bin/env python3
"""Store invariant gate for the unified shloka store (shloka-quality S5).

Hard failures (exit 1):
  - duplicate (parva, adhyaya, verse) keys
  - verse_end < verse; gaps in adhyaya numbering or per-adhyaya verse ranges
  - empty sanskrit / english / english_folded; NULL embedding (shlokas)
  - NULL page (S3: page backfilled for every row from OCR marker pages)
  - non-empty bori_ce (retired column; values were unverifiable)
  - NULL serving-column embedding in existing shloka_chunks rows
  - 'Thus ends' boilerplate in a single-verse english cell whose sanskrit
    is not a colophon

Report-only (never fail; S2/S4 dispositions pending):
  - multi-verse english cells (850 cells carry >1 verse marker — known
    ingestion granularity of the spread-based load, not gluing damage)
  - chunk coverage per parva (Vana chunks land in S4)
  - duplicate sanskrit texts >40 chars (baseline-gated by ingest_check)
  - english cells <120 chars (mostly genuine short verses)
  - bori_ce retired 2026-12-19 (operator decision): must stay empty

Usage:
  store_check.py [--parva N]   (0 = whole store, the default)
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

DB = parva_io.SHLOKAS_DB
KEY_MARK = re.compile(r"\*\*\[\d+\.\d+\.\d+\]")
BOILER = re.compile(r"thus ends|thus concludes|\[colophon:\]", re.I)
COLOPHON_SK = re.compile(r"इति.*ध्याय|समाप्त|ध्यायः[^॥]{0,4}॥", re.S)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parva", type=int, default=0, help="0 = whole store")
    args = ap.parse_args(argv)

    con = duckdb.connect(str(DB), read_only=True)
    try:
        rows = con.execute(
            "SELECT parva, adhyaya, verse, verse_end, english, sanskrit, "
            "english_folded, embedding, bori_ce, page FROM shlokas "
            + ("WHERE parva=?" if args.parva else "")
            + " ORDER BY parva, adhyaya, verse",
            [args.parva] if args.parva else [],
        ).fetchall()
        chunk_parvas = {r[0] for r in con.execute("SELECT DISTINCT parva FROM shloka_chunks").fetchall()}
        chunk_emb_null = con.execute("SELECT count(*) FROM shloka_chunks WHERE embedding IS NULL").fetchone()[0]
        chunk_total = con.execute("SELECT count(*) FROM shloka_chunks").fetchone()[0]
    finally:
        con.close()

    failures: list[str] = []
    warnings: list[str] = []
    seen: set[tuple[int, int, int]] = set()
    adh_of: dict[int, set[int]] = defaultdict(set)
    covered: dict[tuple[int, int], set[int]] = defaultdict(set)
    texts: dict[str, list[tuple[int, int, int]]] = defaultdict(list)
    short_en = defaultdict(int)
    glued = defaultdict(int)
    bori_n = page_n = 0

    for p, a, v, ve, en, sk, folded, emb, bori, page in rows:
        key = (p, a, v)
        if key in seen:
            failures.append(f"{key}: duplicate key")
        seen.add(key)
        adh_of[p].add(a)
        end = ve if ve is not None else v
        if end < v:
            failures.append(f"{key}: verse_end {end} < verse {v}")
        covered[(p, a)].update(range(v, end + 1))
        if not (sk and sk.strip()):
            failures.append(f"{key}: empty sanskrit")
        if not (en and en.strip()):
            failures.append(f"{key}: empty english")
        if not (folded and folded.strip()):
            failures.append(f"{key}: empty english_folded")
        if emb is None:
            failures.append(f"{key}: NULL embedding")
        if page is None:
            failures.append(f"{key}: NULL page")
        if bori:
            failures.append(f"{key}: bori_ce non-empty (retired column)")
        if bori:
            bori_n += 1
        if page is not None:
            page_n += 1
        if en and len(en) < 120:
            short_en[p] += 1
        if sk and len(sk) > 40:
            texts[sk].append(key)
        # Boilerplate hard-fails only on single-verse cells: multi-verse glued
        # cells (850, ingestion granularity) are report-only below — the S2
        # surgical trims removed appended colophons from real single cells.
        if en and len(KEY_MARK.findall(en)) == 1 and BOILER.search(en) \
                and not (sk and COLOPHON_SK.search(sk)):
            failures.append(f"{p}.{a}.{v}: colophon boilerplate in non-colophon english cell")
        if en and len(KEY_MARK.findall(en)) > 1:
            glued[p] += 1

    for p, adhs in sorted(adh_of.items()):
        if adhs != set(range(1, max(adhs) + 1)):
            failures.append(f"parva {p}: adhyaya gaps {sorted(set(range(1, max(adhs) + 1)) - adhs)[:10]}")
    for (p, a), vs in sorted(covered.items()):
        if vs and vs != set(range(1, max(vs) + 1)):
            failures.append(f"{p}.{a}: verse gaps {sorted(set(range(1, max(vs) + 1)) - vs)[:10]}")
    if chunk_emb_null:
        failures.append(f"shloka_chunks: {chunk_emb_null} rows with NULL serving embedding")

    dups = sum(1 for ks in texts.values() if len(ks) > 1)
    if dups:
        warnings.append(f"duplicate sanskrit texts (>40 chars): {dups} group(s) (baseline-gated by ingest_check)")
    for p in sorted(adh_of):
        if p not in chunk_parvas:
            warnings.append(f"parva {p}: shloka_chunks rows = 0 (S4 pending)")
    for p, n in sorted(short_en.items()):
        warnings.append(f"parva {p}: {n} english cells <120 chars (report-only)")
    for p, n in sorted(glued.items()):
        warnings.append(f"parva {p}: {n} multi-verse english cells (ingestion granularity; report-only)")

    print(f"shlokas={len(rows)} parvas={sorted(adh_of)} chunks={chunk_total}")
    print(f"metadata: bori_ce RETIRED ({bori_n} non-empty, must be 0) page {page_n}/{len(rows)}")
    for w in warnings:
        print(f"  ⚠ {w}")
    # cap failure listing
    for f in failures[:20]:
        print(f"  ✗ {f}")
    if len(failures) > 20:
        print(f"  ✗ ... and {len(failures) - 20} more")
    if failures:
        print(f"✗ store_check: {len(failures)} invariant failure(s).", file=sys.stderr)
        return 1
    print("✓ store invariants hold.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
