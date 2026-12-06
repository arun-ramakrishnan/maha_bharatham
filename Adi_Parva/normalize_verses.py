#!/usr/bin/env python3
"""Normalize the pdf_pipeline markdown into a verse-row duckdb table.

Verse rows carry BOTH numberings (Kumbhakonam `1.174.4` and inline
BORI CE tags from the apparatus) plus the English text. Sanskrit text is
added later from the Indra OCR slice (ocr_sanskrit/even_*.txt) via
`attach_sanskrit.py`.

Usage:
  python3 normalize_verses.py [--parva N] [--md path]
    --parva N  parva number (default 1; must be in helpers/parva_io.py PARVA_MAP)
    --md path  override the input markdown path (default: parva_io lookup)
"""
import argparse
import re
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "helpers"))
import parva_io  # noqa: E402

# [P.A.V] or [P.A.V–W] or [P.A.V-W] or †-marked, P = parva number
VERSE_TAG = re.compile(r"\[(\d+)\.(\d+)\.(\d+)(?:[–\-](\d+))?\]")

# inline BORI CE refs: [BORI CE 1.148.3] or [BORI CE 1.148.3–4]
BORI_TAG = re.compile(r"\[BORI CE (\d+)\.(\d+)\.(\d+)(?:[–\-](\d+))?\]")


def clean_lines(text):
    # drop image embeds, page-runner numbers, empty lines
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("![[images/") or re.fullmatch(r"\d+", s):
            continue
        yield s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=1)
    ap.add_argument("--md", type=Path, default=None)
    args = ap.parse_args()

    try:
        short, parva_dir, db_path = parva_io.parva_info(args.parva)
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)

    md = args.md or parva_io.md_path(args.parva, parva_dir)

    text = md.read_text(encoding="utf-8")
    db = duckdb.connect(str(db_path))
    db.execute("DROP TABLE IF EXISTS verses")
    db.execute(
        """
        CREATE TABLE verses (
            parva    INTEGER,      -- Kumbhakonam parva number
            adhyaya  INTEGER,      -- Kumbhakonam adhyāya number
            verse    INTEGER,      -- Kumbhakonam verse number
            verse_end INTEGER,     -- inclusive end when range (multi-verse tag)
            english  TEXT,
            bori_ce TEXT,          -- normalized BORI CE refs found on this line
            sanskrit TEXT DEFAULT NULL,
            page     INTEGER        -- PDF page this verse was pulled from (approx)
        )
        """
    )

    cur_adhyaya = None
    rows = []
    # PDF page: odd English pages are 3105+; the md embeds images named
    # Adhyayas_1_260_p<page>_img<>.jpeg. Keep last seen page as approx anchor.
    page = None
    for ln in clean_lines(text):
        m = re.search(r"_p(\d+)_img", ln)
        if m:
            page = int(m.group(1))
            continue
        m = re.search(r"ADHYĀYA (\d+)\b", ln)
        if m:
            cur_adhyaya = int(m.group(1))
            continue
        m = VERSE_TAG.search(ln)
        if not m or cur_adhyaya is None:
            continue
        pv = int(m.group(1))
        if pv != args.parva:
            continue  # only rows of this parva
        adh = int(m.group(2))
        v = int(m.group(3))
        v_end = int(m.group(4)) if m.group(4) else v
        boris = BORI_TAG.findall(ln)
        bori = ";".join(
            f"{a}.{b}.{c}" + (f"–{d}" if d else "")
            for a, b, c, d in boris
        )
        rows.append((args.parva, adh, v, v_end, ln, bori, page))

    db.executemany(
        "INSERT INTO verses (parva, adhyaya, verse, verse_end, english, bori_ce, page) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    n = db.execute("SELECT COUNT(*) FROM verses").fetchone()[0]
    print(f"parva {args.parva} ({short}): {n} verse rows → {db_path.name}")
    db.close()


if __name__ == "__main__":
    main()
