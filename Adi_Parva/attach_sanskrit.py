#!/usr/bin/env python3
"""Attach Sanskrit (Devanāgarī) text to verse rows from Indra OCR slices.

Slices: ocr_all_even.py output (even_*.txt) or earlier indra_170_178.txt.
Block format: '===== PDF page N =====' then OCR text. Verse-end markers:
' ॥ २४१ ॥ ' (Devanāgarī digits). Chapter headers: '१७४तमः अध्यायः'.

Chapter resolution: a page→adhyāya seed map is built from the pipeline md
(English page header 'ADHYĀYA 174 **3167**' ⇒ Sanskrit page 3166), then
carried forward across pages within a slice.

Usage:
  python3 attach_sanskrit.py [--parva N] [--md path] [--ocr-dir path]
"""
import argparse
import re
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "helpers"))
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
    ap.add_argument("--parva", type=int, default=1)
    ap.add_argument("--md", type=Path, default=None)
    ap.add_argument("--ocr-dir", type=Path, default=None)
    ap.add_argument("--extra-slice", type=Path, default=None)
    args = ap.parse_args()

    try:
        short, parva_dir, db_path = parva_io.parva_info(args.parva)
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)

    md = args.md or parva_io.md_path(args.parva, parva_dir)
    ocr = args.ocr_dir or parva_io.ocr_dir(args.parva, parva_dir)

    page_map = build_page_map(md)
    print("page→adhyāya seeds:", len(page_map))
    db = duckdb.connect(str(db_path))
    total = 0
    slices = []
    if args.extra_slice and args.extra_slice.is_file():
        slices.append(args.extra_slice)
    slices.append(ocr)
    for src in slices:
        files = [src] if src.is_file() else sorted(src.glob("even_*.txt"))
        for f in files:
            rows = parse_slice(f.read_text(encoding="utf-8"), page_map)
            for page, adh, verse, sans in rows:
                db.execute(
                    "UPDATE verses SET sanskrit = ? "
                    "WHERE parva = ? AND adhyaya = ? AND verse = ? "
                    "AND (sanskrit IS NULL OR sanskrit = '')",
                    [sans, args.parva, adh, verse],
                )
                total += 1
    print(
        f"processed {total} verse-mark lines; rows with sanskrit: "
        f"{db.execute('SELECT COUNT(*) FROM verses WHERE sanskrit IS NOT NULL').fetchone()[0]}"
    )
    db.close()


if __name__ == "__main__":
    main()
