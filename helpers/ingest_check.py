#!/usr/bin/env python3
"""ingest-check: post-ingest integrity census for the unified verse store.

Guard rail for the recurring ingest glitches (doc/procedures/parva_parse.md
§4.7). Reports, per parva:

  null            rows with no sanskrit
  fragment        sanskrit lacks its OWN verse marker (range-aware)
  multi_marker    cells carrying more than one ॥ N ॥ (concatenated chunks)
  dup_groups      identical chunk texts (>40 chars) shared by several rows
  marker_lost     NULL rows whose verse marker appears NOWHERE in the
                  bracketing OCR pages (the OCR genuinely lost it)
  marker_present  NULL rows whose marker IS in the bracketing OCR pages
                  (an attach/parse bug, not an OCR gap)
  no_bracket      NULL rows with no neighbouring OCR page to bracket them
  no_context      OCR pages parsed before any chapter seed
  seed_issue      non-monotonic page→adhyaya seed map (window-bug class)

`--check` compares against a baseline JSON and exits 1 when any metric
REGRESSES (higher than baseline). `--update-baseline` rewrites it after a
deliberate repair.

Usage:
  .venv/bin/python3 helpers/ingest_check.py                 # census only
  .venv/bin/python3 helpers/ingest_check.py --check         # baseline gate
  .venv/bin/python3 helpers/ingest_check.py --update-baseline
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io
from attach_sanskrit import build_page_map, chapter_seeds, parse_slice

MARK = re.compile(r"॥\s*([०-९]+)\s*॥")
BLOCK = re.compile(r"===== PDF page (\d+) =====")
DEV = str.maketrans("०१२३४५६७८९", "0123456789")

DEFAULT_BASELINE = parva_io.ROOT / "doc" / "ingest_baseline.json"
# metrics compared against the baseline (monotonic: higher = worse)
GATED = ("null", "fragment", "multi_marker", "dup_groups")


def marks_of(s):
    return [int(m.group(1).translate(DEV)) for m in MARK.finditer(s or "")]


def page_marker_index(text):
    """page -> set of verse markers printed on that page."""
    idx = defaultdict(set)
    parts = BLOCK.split(text)
    for i in range(1, len(parts) - 1, 2):
        page = int(parts[i])
        idx[page].update(int(m.translate(DEV)) for m in MARK.findall(parts[i + 1]))
    return idx


def fetch_rows(db, parva):
    """Store rows for one parva: (adhyaya, verse, verse_end, sanskrit)."""
    return db.execute(
        "SELECT adhyaya, verse, verse_end, sanskrit FROM shlokas WHERE parva=? ORDER BY adhyaya, verse",
        [parva],
    ).fetchall()


def store_counts(rows):
    """Cheap store-side census (the GATED four) — no OCR or md scan.

    Shared by `census_parva` and by the render-side preflight in
    `helpers/render_extract.py`, so "regressed" means one thing everywhere.
    """
    out = {"rows": len(rows), "null": 0, "fragment": 0, "multi_marker": 0}
    texts = defaultdict(list)
    for a, v, ve, s in rows:
        if not s:
            out["null"] += 1
            continue
        mk = marks_of(s)
        if len(mk) > 1:
            out["multi_marker"] += 1
        if not set(mk) & set(range(v, (ve or v) + 1)):
            out["fragment"] += 1
        if len(s) > 40:
            texts[s].append((a, v))
    out["dup_groups"] = sum(1 for ks in texts.values() if len(ks) > 1)
    return out


def regressed(base_entry, out):
    """Gated metrics worse than the baseline entry (empty list = fine)."""
    return [f"{k} {base_entry[k]}→{out[k]}" for k in GATED if out[k] > base_entry[k]]


def census_parva(db, parva):
    short, pdir, _ = parva_io.parva_info(parva)
    md = parva_io.md_path(parva, pdir)
    ocr_dir = parva_io.ocr_dir(parva, pdir)

    rows = fetch_rows(db, parva)

    out = dict.fromkeys(
        ("rows", "null", "fragment", "multi_marker", "dup_groups",
         "marker_lost", "marker_present", "no_bracket", "no_context",
         "dup_ocr_pages"), 0)
    out.update(store_counts(rows))
    out["seed_issue"] = None

    try:
        page_map = build_page_map(md)
        chapter_seeds(page_map)  # monotonic validation only
    except ValueError as e:
        page_map = {}
        out["seed_issue"] = str(e)

    truth = {}          # (adhyaya, verse) -> page
    page_marks = defaultdict(set)
    ocr_pages = []
    for f in sorted(ocr_dir.glob("even_*.txt")):
        text = f.read_text(encoding="utf-8")
        diag = {}
        for page, adh, verse, _t in parse_slice(text, page_map, diag):
            truth.setdefault((adh, verse), page)
        out["no_context"] += len(diag.get("pages_no_context", []))
        ocr_pages.extend(diag.get("pages", []))
        for pg, ms in page_marker_index(text).items():
            page_marks[pg] |= ms
    out["dup_ocr_pages"] = len(ocr_pages) - len(set(ocr_pages))

    byadh = defaultdict(list)
    for (a, v), pg in truth.items():
        byadh[a].append((v, pg))
    for a in byadh:
        byadh[a].sort()

    def bracket(adh, v):
        lst = byadh.get(adh, [])
        prev = [pg for vv, pg in lst if vv < v]
        nxt = [pg for vv, pg in lst if vv > v]
        if prev and nxt:
            return prev[-1], nxt[0]
        if nxt:
            return nxt[0], nxt[0]
        if prev:
            return prev[-1], prev[-1]
        return None

    for a, v, ve, s in rows:
        if s:
            continue
        b = bracket(a, v)
        if b is None:
            out["no_bracket"] += 1
            continue
        lo, hi = b
        allowed = set(range(v, (ve or v) + 1))
        found = any(page_marks.get(p, set()) & allowed for p in range(max(2, lo - 2), hi + 3, 2))
        out["marker_present" if found else "marker_lost"] += 1

    return short, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=0, help="0 = every registered parva")
    ap.add_argument("--check", action="store_true", help="gate against the baseline")
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    args = ap.parse_args()

    db = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        parvas = [args.parva] if args.parva else sorted(parva_io.PARVA_MAP)
        results = {}
        for p in parvas:
            short, out = census_parva(db, p)
            results[str(p)] = out
            print(f"parva {p} ({short}): " + " ".join(
                f"{k}={out[k]}" for k in
                ("rows", "null", "fragment", "multi_marker", "dup_groups",
                 "marker_lost", "marker_present", "no_bracket", "no_context",
                 "dup_ocr_pages")))
            if out["seed_issue"]:
                print(f"  SEED MAP BROKEN: {out['seed_issue']}")
    finally:
        db.close()

    if args.update_baseline:
        base = json.loads(args.baseline.read_text()) if args.baseline.exists() else {}
        for p, out in results.items():
            base[p] = {k: out[k] for k in GATED}
        args.baseline.write_text(json.dumps(base, indent=1) + "\n")
        print(f"baseline written: {args.baseline}")

    if args.check:
        if not args.baseline.exists():
            print(f"no baseline at {args.baseline} — run --update-baseline first", file=sys.stderr)
            return 1
        base = json.loads(args.baseline.read_text())
        rc = 0
        for p, out in results.items():
            b = base.get(p)
            if not b:
                print(f"parva {p}: no baseline entry (--update-baseline to adopt)")
                continue
            worse = regressed(b, out)
            if worse:
                rc = 1
                print(f"parva {p}: REGRESSED " + ", ".join(worse), file=sys.stderr)
        if rc == 0:
            print("ingest-check: no regressions against baseline")
        return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
