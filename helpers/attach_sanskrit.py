#!/usr/bin/env python3
"""Attach Sanskrit (Devanāgarī) to verse rows in the UNIFIED verse store.

Single-DB successor of the legacy per-parva Parvas/<X>_Parva/attach_sanskrit.py.
Reads Indra OCR slices (ocr_all_even.py output, `even_*.txt`) and fills the
`sanskrit` column of `shlokas` rows for the given parva — only where NULL
(idempotent; safe to re-run after a higher-DPI pass).

Block format: `===== PDF page N =====` then OCR text. Verse-end markers
`॥ २४१ ॥` (Devanāgarī digits); chapter headers `१७४तमः अध्यायः`. A
page→adhyāya seed map is built from the pipeline md (`ADHYĀYA 174 **3167**`
⇒ Sanskrit page 3166), then carried forward across pages.

Usage:
  .venv/bin/python3 helpers/attach_sanskrit.py --parva 3 [--md path] [--ocr-dir path]
"""
import argparse
import re
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402

DEV = str.maketrans("०१२३४५६७८९", "0123456789")


def to_int(s):
    try:
        return int(s.translate(DEV))
    except ValueError:
        return None


VERSE_MARK = re.compile(r"॥\s*([०-९]+)\s*॥")
CHAP = re.compile(r"([०-९]+)\s*तमः\s*अध्यायः")
PAGE2ADH = re.compile(r"ADHYĀYA (\d+)\s*\*\*(\d+)\*\*")


def build_page_map(md_path):
    m = {}
    for ln in md_path.read_text(encoding="utf-8").splitlines():
        hit = PAGE2ADH.search(ln)
        if hit:
            adh, epage = int(hit.group(1)), int(hit.group(2))
            m[epage - 1] = adh  # even page preceding the English page
    return m


def parse_slice(text, page_map):
    out = []
    page = None
    cur_adh = None
    for raw in text.splitlines():
        s = raw.strip()
        m = re.match(r"===== PDF page (\d+) =====", s)
        if m:
            page = int(m.group(1))
            cur_adh = page_map.get(page, cur_adh)  # seed page, carry over
            continue
        if page is None:
            continue
        m = CHAP.search(s)
        if m:
            cur_adh = to_int(m.group(1))
            continue
        vs = VERSE_MARK.findall(s)
        if vs and cur_adh:
            for v in vs:
                vi = to_int(v)
                if vi is not None:
                    out.append((page, cur_adh, vi, s))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, required=True)
    ap.add_argument("--md", type=Path, default=None)
    ap.add_argument("--ocr-dir", type=Path, default=None)
    ap.add_argument("--extra-slice", type=Path, default=None)
    args = ap.parse_args()

    short, parva_dir, _legacy_db = parva_io.parva_info(args.parva)
    md = args.md or parva_io.md_path(args.parva, parva_dir)
    ocr = args.ocr_dir or parva_io.ocr_dir(args.parva, parva_dir)

    page_map = build_page_map(md)
    print("page→adhyāya seeds:", len(page_map))
    db = duckdb.connect(str(parva_io.SHLOKAS_DB))
    try:
        total = 0
        slices = []
        if args.extra_slice and args.extra_slice.is_file():
            slices.append(args.extra_slice)
        slices.append(ocr)
        for src in slices:
            files = [src] if src.is_file() else sorted(Path(src).glob("even_*.txt"))
            for f in files:
                rows = parse_slice(f.read_text(encoding="utf-8"), page_map)
                for page, adh, verse, sans in rows:
                    db.execute(
                        "UPDATE shlokas SET sanskrit = ? "
                        "WHERE parva = ? AND adhyaya = ? AND verse = ? "
                        "AND (sanskrit IS NULL OR sanskrit = '')",
                        [sans, args.parva, adh, verse],
                    )
                    total += 1
        print(
            f"processed {total} verse-mark lines; parva {args.parva} rows with sanskrit: "
            f"{db.execute('SELECT COUNT(*) FROM shlokas WHERE parva=? AND sanskrit IS NOT NULL', [args.parva]).fetchone()[0]}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
