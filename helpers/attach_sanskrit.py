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

Every run ends with a CENSUS (markers seen, rows filled, already present,
no matching DB row, markers dropped for lack of chapter context) and the
remaining NULL count. `--strict` turns a suspicious census into exit 1.

Usage:
  .venv/bin/python3 helpers/attach_sanskrit.py --parva 3 [--md path] [--ocr-dir path]
  .venv/bin/python3 helpers/attach_sanskrit.py --parva 3 --strict
"""
import argparse
import re
import sys
from itertools import pairwise
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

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
    """Even PDF page -> adhyaya, one entry per seeded page.

    NOTE: this maps EVERY seeded page to its chapter, so inverting it
    naively (`seed_of = {a: pg for pg, a in map.items()}`) keeps the LAST
    page of each chapter and silently collapses chapter windows. For
    windows use chapter_seeds().
    """
    m = {}
    for ln in md_path.read_text(encoding="utf-8").splitlines():
        hit = PAGE2ADH.search(ln)
        if hit:
            adh, epage = int(hit.group(1)), int(hit.group(2))
            m[epage - 1] = adh  # even page preceding the English page
    return m


def chapter_seeds(page_map):
    """First even page of every adhyaya, monotonic-validated.

    The single sanctioned way to derive chapter page windows
    (ocr targeting, bracket windows, coverage checks).
    """
    first = {}
    for pg in sorted(page_map):
        first.setdefault(page_map[pg], pg)
    adhs = sorted(first)
    for a, b in pairwise(adhs):
        if not (a < b and first[a] < first[b]):
            raise ValueError(
                f"non-monotonic seed map: adhyaya {a} page {first[a]} vs "
                f"adhyaya {b} page {first[b]}"
            )
    return first


def parse_slice(text, page_map, diag=None):
    """Parse slice blocks into (page, adhyaya, verse, line) rows.

    diag (optional dict) is filled with:
      pages              every page block seen
      pages_no_context   pages seen before any seed (chapter context unknown)
      marker_lines       lines carrying at least one verse marker
      dropped_no_adhyaya marker lines dropped because no chapter context
    """
    out = []
    page = None
    cur_adh = None
    pending = ""
    for raw in text.splitlines():
        s = raw.strip()
        m = re.match(r"===== PDF page (\d+) =====", s)
        if m:
            page = int(m.group(1))
            cur_adh = page_map.get(page, cur_adh)  # seed page, carry over
            if diag is not None:
                diag.setdefault("pages", []).append(page)
                if cur_adh is None:
                    diag.setdefault("pages_no_context", []).append(page)
            continue
        if page is None:
            continue
        m = CHAP.search(s)
        if m:
            # The md seed map is authoritative when this page has a seed:
            # an OCR chapter heading can drop a tens digit (Virata p.1132
            # reads ६तमः for adh. 61), which would otherwise override the
            # correct seed for the whole first page. Only trust the in-slice
            # heading on unseeded pages.
            if page not in page_map:
                cur_adh = to_int(m.group(1))
                pending = ""
            continue
        matches = list(VERSE_MARK.finditer(s))
        if matches:
            if diag is not None:
                diag["marker_lines"] = diag.get("marker_lines", 0) + 1
            if not cur_adh:
                if diag is not None:
                    diag["dropped_no_adhyaya"] = diag.get("dropped_no_adhyaya", 0) + 1
                continue
            # A marker line may carry several verses (whole-column OCR
            # lines, Virata): split at each verse-end marker so each
            # segment ends at its own marker. Text trailing after the
            # last marker (next verse's start / speaker line) is carried
            # into the following segment. Single-marker lines reduce to
            # the previous whole-line behaviour (minus trailing text,
            # which the carry-over preserves for the next verse).
            joined = pending + s
            start = 0
            for hit in VERSE_MARK.finditer(joined):
                seg = joined[start:hit.end()].strip().lstrip("|").strip()
                start = hit.end()
                vi = to_int(hit.group(1))
                if vi is not None and seg:
                    out.append((page, cur_adh, vi, seg))
            pending = joined[start:]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, required=True)
    ap.add_argument("--md", type=Path, default=None)
    ap.add_argument("--ocr-dir", type=Path, default=None)
    ap.add_argument("--extra-slice", type=Path, default=None)
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 when the census is suspicious (see docstring)")
    args = ap.parse_args()

    _short, parva_dir, _legacy_db = parva_io.parva_info(args.parva)
    md = args.md or parva_io.md_path(args.parva, parva_dir)
    ocr = args.ocr_dir or parva_io.ocr_dir(args.parva, parva_dir)

    page_map = build_page_map(md)
    print("page→adhyāya seeds:", len(page_map))
    db = duckdb.connect(str(parva_io.SHLOKAS_DB))
    try:
        total = {"marker_lines": 0, "filled": 0, "already": 0,
                 "no_row": 0, "dropped_no_adhyaya": 0, "pages": 0}
        slices = []
        if args.extra_slice and args.extra_slice.is_file():
            slices.append(args.extra_slice)
        slices.append(ocr)
        for src in slices:
            files = [src] if src.is_file() else sorted(Path(src).glob("even_*.txt"))
            for f in files:
                diag = {}
                rows = parse_slice(f.read_text(encoding="utf-8"), page_map, diag)
                db.execute("BEGIN")
                for page, adh, verse, sans in rows:
                    row = db.execute(
                        "SELECT sanskrit IS NULL OR sanskrit = '' FROM shlokas "
                        "WHERE parva = ? AND adhyaya = ? AND verse = ?",
                        [args.parva, adh, verse],
                    ).fetchone()
                    if row is None:
                        total["no_row"] += 1
                        continue
                    if row[0]:
                        db.execute(
                            "UPDATE shlokas SET sanskrit = ? "
                            "WHERE parva = ? AND adhyaya = ? AND verse = ? "
                            "AND (sanskrit IS NULL OR sanskrit = '')",
                            [sans, args.parva, adh, verse],
                        )
                        total["filled"] += 1
                    else:
                        total["already"] += 1
                db.execute("COMMIT")
                total["marker_lines"] += diag.get("marker_lines", 0)
                total["dropped_no_adhyaya"] += diag.get("dropped_no_adhyaya", 0)
                total["pages"] += len(diag.get("pages", []))

        remaining = db.execute(
            "SELECT COUNT(*) FROM shlokas WHERE parva=? AND (sanskrit IS NULL OR sanskrit='')",
            [args.parva],
        ).fetchone()[0]
        print(
            "census: pages={pages} marker_lines={marker_lines} filled={filled} "
            "already={already} no_row={no_row} dropped_no_adhyaya={dropped_no_adhyaya}".format(**total)
        )
        print(f"parva {args.parva}: remaining sanskrit NULL = {remaining}")
        if args.strict:
            bad = []
            if total["dropped_no_adhyaya"]:
                bad.append(f"{total['dropped_no_adhyaya']} marker lines dropped (no chapter context)")
            if total["marker_lines"] and total["no_row"] > max(10, 0.05 * total["marker_lines"]):
                bad.append(f"{total['no_row']} markers matched no DB row "
                           f"({total['no_row'] / total['marker_lines']:.1%})")
            if total["marker_lines"] and not (total["filled"] or total["already"]):
                bad.append("markers seen but nothing matched")
            if bad:
                print("STRICT FAIL: " + "; ".join(bad), file=sys.stderr)
                sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
