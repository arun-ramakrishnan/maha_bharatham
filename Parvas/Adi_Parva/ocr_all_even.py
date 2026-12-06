import sys, time
from pathlib import Path
import pymupdf

BASE = "/home/arun/Research/findata-graph"
sys.path.insert(0, BASE)
from helpers.pdf.indra_engine import convert as indra_convert

SRC = "/mnt/scratch/sync/Books/Sanskrit/MahaBharatha/Adi Parva/Adhyayas_1_260.pdf"
OUTDIR = Path("/home/arun/Research/sanathanam/Parvas/Adi_Parva/ocr_sanskrit")
OUTDIR.mkdir(parents=True, exist_ok=True)

# Even-numbered PDF pages carry Sanskrit (odd carry English). 4,523 pages total.
pdf = pymupdf.open(SRC)
CHUNK = 8  # pages per output file (bound memory + resumability)
for start in range(2, pdf.page_count + 1, 2 * CHUNK):
    pages = list(range(start, min(start + 2 * CHUNK, pdf.page_count + 1), 2))
    if not pages:
        continue
    outfile = OUTDIR / f"even_{pages[0]:04d}-{pages[-1]:04d}.txt"
    if outfile.exists():
        continue
    tmp = pymupdf.open()
    for p in pages:
        tmp.insert_pdf(pdf, from_page=p - 1, to_page=p - 1)
    tmppath = OUTDIR / "tmp_slice.pdf"
    tmp.save(tmppath)
    try:
        res = indra_convert(tmppath)
        with open(outfile, "w", encoding="utf-8") as f:
            for pg, r in zip(pages, res):
                md = r.get("markdown", {}).get("text", "")
                f.write(f"\n===== PDF page {pg} =====\n{md.strip()}\n")
        print("wrote", outfile.name, flush=True)
    finally:
        tmppath.unlink(missing_ok=True)
print("ALL DONE")
