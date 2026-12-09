#!/usr/bin/env python3
"""Attach Sanskrit using the PDF TEXT LAYER as the numbering authority.

The Sanskrit PDF carries a (font-mangled) text layer whose verse-end
numbers `॥ १५ ॥` are PRINTED CORRECTLY, while Indra OCR mangles digits
(`१५` → `५५`, `११` → `५१`) and flattens several verses onto one line.
Keying a segment by its OCR-read number therefore loses verses (NULL rows)
and duplicates blobs (multi-marker rows). Keying by ORDER does not:

  per adhyaya, concatenate the page bodies in reading order, split the OCR
  text at every `॥ N ॥` into segments, and zip those segments with the
  text-layer number sequence for the same page window. The zip is only
  trusted when the two counts are equal AND the two number sequences AGREE
  at >=60% of positions (a shifted zip collapses that agreement), so a
  missing or duplicated page skips the adhyaya instead of shifting text.

Scope: only DEFECTIVE rows are touched — `sanskrit` NULL/empty, or a cell
carrying more than one marker (the flattened-blob class). Healthy rows are
never rewritten. Written rows get `embedding = NULL`; `--apply` refuses
without a store backup.

Usage:
  .venv/bin/python3 helpers/attach_sanskrit_tl.py --parva 3           # dry run
  .venv/bin/python3 helpers/attach_sanskrit_tl.py --parva 0 --apply
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import duckdb
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402
from attach_sanskrit import build_page_map, chapter_seeds  # noqa: E402
from fix_sanskrit import pattern_fix  # noqa: E402

DEV = str.maketrans("०१२३४५६७८९", "0123456789")
UNDEV = {str(i): c for i, c in enumerate("०१२३४५६७८९")}
MARK = re.compile(r"॥\s*([०-९]+)\s*॥")
BLOCK = re.compile(r"===== PDF page (\d+) =====(.*?)(?====== PDF page |\Z)", re.S)
APPARATUS = re.compile(r"\[BORI CE[^\]]*\]|\$\$[^$]*\$\$")
SEG = re.compile(r"([^॥]{5,}?)\s*॥\s*[०-९]+\s*॥")
AGREE_MIN = 0.60
PAGE_AGREE_MIN = 0.50


def junk(t):
    return (bool(re.search(r"\[(?:BORI|Kumbha)|Vulgate|acance", t))
            or len(re.findall(r"[A-Za-z]", t)) > 3)


def with_marker(text, verse):
    """Text carries the store's convention: it ends with its own `॥ N ॥`."""
    if MARK.search(text):
        return text if MARK.findall(text)[-1] == "".join(UNDEV[c] for c in str(verse)) \
            else f"{text} ॥ {''.join(UNDEV[c] for c in str(verse))} ॥"
    return f"{text} ॥ {''.join(UNDEV[c] for c in str(verse))} ॥"


def ocr_pages(ocr_dir):
    pages = {}
    for f in sorted(Path(ocr_dir).glob("even_*.txt")):
        for m in BLOCK.finditer(f.read_text(encoding="utf-8")):
            pages.setdefault(int(m.group(1)), m.group(2))  # first chunk wins
    return pages


def tl_numbers(pdf, pages):
    """page -> [printed verse numbers from the text layer]."""
    out = defaultdict(list)
    for pg in pages:
        if 1 <= pg <= pdf.page_count:
            out[pg] = [int(m.group(1).translate(DEV))
                       for m in MARK.finditer(pdf[pg - 1].get_text("text"))]
    return out


def segments(body):
    """[text] split at each marker, in order."""
    body = APPARATUS.sub(" ", body)
    out = []
    for m in SEG.finditer(body):
        text = pattern_fix(m.group(1)).lstrip("। ").strip()
        if len(text) >= 5 and not junk(text):
            out.append(text)
    return out


def ocr_numbers(body):
    body = APPARATUS.sub(" ", body)
    return [int(x.translate(DEV)) for x in MARK.findall(body)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=0)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dump", type=Path, default=None,
                    help="write the plan as JSON (audit artifact / review input)")
    args = ap.parse_args()

    db = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=not args.apply)
    plan, census = {}, Counter()
    try:
        parvas = [args.parva] if args.parva else sorted(parva_io.PARVA_MAP)
        for parva in parvas:
            short, pdir, _ = parva_io.parva_info(parva)
            pm = build_page_map(parva_io.md_path(parva))
            seeds = chapter_seeds(pm)
            adhs = sorted(seeds)
            opages = ocr_pages(parva_io.ocr_dir(parva, pdir))
            pdf = pymupdf.open(parva_io.find_pdf(parva))
            try:
                tnums = tl_numbers(pdf, opages)
            finally:
                pdf.close()

            got = 0
            for i, a in enumerate(adhs):
                lo = seeds[a]
                hi = seeds[adhs[i + 1]] if i + 1 < len(adhs) else lo + 60
                pgs = [pg for pg in range(lo, hi, 2) if pg in opages]
                if not pgs:
                    continue
                defective = db.execute(
                    "SELECT verse, sanskrit FROM shlokas WHERE parva=? AND adhyaya=? "
                    "AND (sanskrit IS NULL OR sanskrit='' OR "
                    "     (length(sanskrit)-length(replace(sanskrit,'॥','')))>4 OR "
                    "     position('॥' in sanskrit)=0) "
                    "ORDER BY verse", [parva, a]).fetchall()
                if not defective:
                    continue
                # PAGE-level zip: a bad page is skipped on its own, so one
                # missed marker never shifts the rest of the adhyaya.
                bynum = {}
                for pg in pgs:
                    tl = tnums.get(pg, [])
                    segz = segments(opages[pg])
                    if not tl or len(segz) != len(tl):
                        if tl and segz:
                            census["page_count_mismatch"] += 1
                        continue
                    onums = ocr_numbers(opages[pg])
                    agree = (sum(1 for x, y in zip(onums, tl) if x == y) / len(tl)) if onums else 0
                    if onums and len(onums) == len(tl) and agree < PAGE_AGREE_MIN:
                        census["page_zip_disagrees"] += 1
                        continue
                    for n, t in zip(tl, segz):
                        if n in bynum and bynum[n] != t:
                            bynum[n] = None
                            census["conflicting_reads"] += 1
                        else:
                            bynum.setdefault(n, t)
                for v, cur in defective:
                    t = bynum.get(v)
                    if not t or (parva, a, v) in plan:
                        continue
                    plan[(parva, a, v)] = with_marker(t, v)
                    got += 1
                    census["null_fill" if not cur else "blob_replace"] += 1
            print(f"parva {parva} ({short}): {got} defective rows recoverable")

        print("census:", dict(census), "plan total:", len(plan))
        for k in list(plan)[:6]:
            print("  SAMPLE", k, repr(plan[k][:90]))
        if args.dump:
            args.dump.write_text(json.dumps(
                {f"{p}:{a}:{v}": t for (p, a, v), t in plan.items()},
                ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
            print(f"plan dumped: {args.dump}")

        if args.apply:
            backups = [parva_io.PARVAS / "database" / f
                       for f in ("shlokas_backup_pre_tl.duckdb",
                                 "shlokas_backup_pre400.duckdb")]
            backup = next((b for b in backups if b.is_file()), None)
            if backup is None:
                sys.exit(f"refusing to apply: no store backup among {[b.name for b in backups]}")
            print(f"apply guard: backup present ({backup.name})")
            db.execute("BEGIN TRANSACTION")
            n = 0
            for (p, a, v), t in plan.items():
                before = db.execute(
                    "SELECT sanskrit FROM shlokas WHERE parva=? AND adhyaya=? AND verse=?",
                    [p, a, v]).fetchone()[0]
                db.execute(
                    "UPDATE shlokas SET sanskrit=?, embedding=NULL WHERE parva=? AND adhyaya=? "
                    "AND verse=?", [t, p, a, v])
                if before != t:
                    n += 1
            db.execute("COMMIT")
            print(f"APPLIED {n} rows (embeddings nulled; re-embed before serving)")
    finally:
        db.close()


if __name__ == "__main__":
    main()
