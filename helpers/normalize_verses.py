#!/usr/bin/env python3
"""Normalize a parva's pdf_pipeline markdown into the UNIFIED verse store.

Single-DB successor of the legacy per-parva Parvas/<X>_Parva/normalize_verses.py
(those are frozen; their per-parva DBs live in Parvas/legacy/). Rows land in
Parvas/database/shlokas.duckdb `shlokas` tagged with the parva number, embedding NULL
(embed pass fills it, resumable) and english_folded filled inline.

Verse rows carry BOTH numberings (Kumbhakonam `3.14.7` and inline BORI CE
tags) plus the English text. Sanskrit is attached later from the Indra OCR
slices (ocr_sanskrit/even_*.txt) via the attach pass.

Usage:
  .venv/bin/python3 helpers/normalize_verses.py --parva 3 [--md path] [--dry-run]
    --parva N   parva number (must be in helpers/parva_io.py PARVA_MAP)
    --md path   override input markdown (default: parva_io lookup)
    --dry-run   parse and report counts, NO writes

The parva's rows are REPLACED on write (DELETE WHERE parva=N first) —
a fresh parva ingest; sibling parvas are untouched. An already-embedded
parva would lose its vectors, so a guard refuses --parva rewrite when
embedded rows exist for it unless --force.
"""
import argparse
import re
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import name_aliases
import parva_io
import verse_md

# [P.A.V] or [P.A.V–W] or [P.A.V-W] or †-marked, P = parva number
VERSE_TAG = verse_md.VERSE_TAG

# inline BORI CE refs: [BORI CE 1.148.3] or [BORI CE 1.148.3–4]
BORI_TAG = verse_md.BORI_TAG


def clean_lines(text):
    # drop image embeds, page-runner numbers, empty lines
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("![[images/") or re.fullmatch(r"\d+", s):
            continue
        yield s


def parse(md_path, parva):
    text = md_path.read_text(encoding="utf-8")
    cur_adhyaya = None
    rows = []
    page = None
    block: list[str] | None = None
    block_page = None

    def flush():
        nonlocal block
        if block is None:
            return
        joined = " ".join(block).strip()
        m = VERSE_TAG.search(joined)
        if m and int(m.group(1)) == parva:
            adh = int(m.group(2))
            v = int(m.group(3))
            v_end = int(m.group(4)) if m.group(4) else v
            boris = BORI_TAG.findall(joined)
            bori = ";".join(
                f"{a}.{b}.{c}" + (f"–{d}" if d else "")
                for a, b, c, d in boris
            )
            rows.append((parva, adh, v, v_end, joined, bori, block_page))
        block = None

    for ln in clean_lines(text):
        m = re.search(r"_p(\d+)_img", ln)
        if m:
            page = int(m.group(1))
            continue
        m = re.search(r"ADHYĀYA (\d+)\b", ln)
        if m:
            flush()
            cur_adhyaya = int(m.group(1))
            continue
        m = VERSE_TAG.search(ln)
        if m:
            flush()
            if cur_adhyaya is None:
                continue
            block = [ln]
            block_page = page
            continue
        if block is None:
            continue
        if verse_md.stops_continuation(ln):
            flush()
            continue
        block.append(ln)
    flush()
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, required=True)
    ap.add_argument("--md", type=Path, default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="allow replacing a parva that already has embedded rows")
    args = ap.parse_args()

    short, parva_dir, _legacy_db = parva_io.parva_info(args.parva)
    md = args.md or parva_io.md_path(args.parva, parva_dir)
    rows = parse(md, args.parva)
    chs = sorted({r[1] for r in rows})
    print(f"parva {args.parva} ({short}): {len(rows)} verse rows, "
          f"{len(chs)} adhyayas ({chs[0]}–{chs[-1]}) from {md.name}")

    if args.dry_run:
        print("dry-run: no writes")
        return

    db = duckdb.connect(str(parva_io.SHLOKAS_DB))
    try:
        embedded = db.execute(
            "SELECT count(*) FROM shlokas WHERE parva=? AND embedding IS NOT NULL",
            [args.parva],
        ).fetchone()[0]
        if embedded and not args.force:
            sys.exit(f"refusing: parva {args.parva} has {embedded} embedded rows "
                     f"(--force to overwrite; you would lose the vectors)")
        db.execute("BEGIN")
        db.execute("DELETE FROM shlokas WHERE parva=?", [args.parva])
        db.executemany(
            "INSERT INTO shlokas (parva, adhyaya, verse, verse_end, english, "
            "bori_ce, sanskrit, page, embedding, english_folded) "
            "VALUES (?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?)",
            [(p, a, v, ve, en, bo, pg, name_aliases.fold(en))
             for p, a, v, ve, en, bo, pg in rows],
        )
        db.execute("COMMIT")
        n = db.execute(
            "SELECT count(*) FROM shlokas WHERE parva=?", [args.parva]
        ).fetchone()[0]
        total = db.execute("SELECT count(*) FROM shlokas").fetchone()[0]
        print(f"parva {args.parva}: {n} rows in shlokas (store total {total}); "
              f"sanskrit+embedding NULL until attach/embed passes")
    finally:
        db.close()


if __name__ == "__main__":
    main()
