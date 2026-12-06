#!/usr/bin/env python3
"""Indra OCR over even-numbered PDF pages (the Sanskrit side), parva-aware.

Usage: ocr_all_even.py [--parva N] [--dpi 300]

Even PDF pages carry Sanskrit, odd carry English. Outputs one .txt per
8-page chunk into <parva_dir>/ocr_sanskrit/ (resumable: skips existing).
"""
import argparse
import sys
from pathlib import Path

BASE = "/home/arun/Research/findata-graph"
sys.path.insert(0, BASE)
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pymupdf  # noqa: E402
from helpers.pdf.indra_engine import convert as indra_convert  # noqa: E402
from parva_io import find_pdf, ocr_dir  # noqa: E402

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=1)
    ap.add_argument("--dpi", type=float, default=300)
    args = ap.parse_args()

    src = find_pdf(args.parva)
    if src is None:
        sys.exit(f"no PDF found for parva {args.parva} (parva_io.find_pdf)")
    outdir = ocr_dir(args.parva)
    outdir.mkdir(parents=True, exist_ok=True)

    pdf = pymupdf.open(src)
    CHUNK = 8  # pages per output file (bound memory + resumability)
    done = 0
    for start in range(2, pdf.page_count + 1, 2 * CHUNK):
        pages = list(range(start, min(start + 2 * CHUNK, pdf.page_count + 1), 2))
        if not pages:
            continue
        outfile = outdir / f"even_{pages[0]:04d}-{pages[-1]:04d}.txt"
        if outfile.exists():
            continue
        tmp = pymupdf.open()
        for p in pages:
            tmp.insert_pdf(pdf, from_page=p - 1, to_page=p - 1)
        tmppath = outdir / "tmp_slice.pdf"
        tmp.save(tmppath)
        try:
            res = indra_convert(tmppath, dpi=args.dpi)
            with open(outfile, "w", encoding="utf-8") as f:
                for pg, r in zip(pages, res):
                    md = r.get("markdown", {}).get("text", "")
                    f.write(f"\n===== PDF page {pg} =====\n{md.strip()}\n")
            done += len(pages)
            print(f"wrote {outfile.name} ({len(pages)} pages)", flush=True)
        finally:
            tmppath.unlink(missing_ok=True)
    print(f"ALL DONE — {done} even pages @ {args.dpi:.0f} DPI")

if __name__ == "__main__":
    main()
