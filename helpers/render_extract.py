#!/usr/bin/env python3
"""Extract full per-verse text (EN + SK) for a shloka range.

EN: joined from the pdf_pipeline md spreads (full translations — the
store `english` column carries only the first printed line per verse,
truncation bug found 2026-12-07).
SK: per-verse Devanagari from the raw OCR even-page text, sliced by
KM ॥ न ॥ markers within the adhyaya's page bounds (store `sanskrit`
is page-glued and misaligned in KM/BORI annex zones).

Usage:
  .venv/bin/python3 helpers/render_extract.py --parva 1 --adhyaya 7 --lo 1 --hi 20
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import parva_io  # noqa: E402

import duckdb  # noqa: E402

_DEV_RE = re.compile(r"[\u0900-\u097F]")
_SKIP_RE = re.compile(
    r"^(!\[\[|_\[BORI|\*\*\d+\*\*$|पाठ्यान्तराणि|Textual|Spread|COMMENTARY|"
    r"ADHYĀYA|PARVA I|श्रीम|\*\*_Thus ends)"
)
# verse key may carry speaker attribution inside the bold:
#   **[1.85.10] Aṣṭaka said:** text...   or   **[1.85.9]** text...
_VERSERE = re.compile(r"\*\*\[(\d+)\.(\d+)\.(\d+)\]\s*[^*]*\*\* ?(.*)")
# verse keys can carry a footnote-junk prefix (_†_ ) from the previous verse's
# apparatus spilling onto the line — strip it; the key is still the anchor
_DAGGER = re.compile(r"^(?:_†_\s*)+")
_PAGESPLIT = re.compile(r"===== PDF page (\d+) =====\n(.*?)(?====== PDF page|\Z)", re.S)
_MARK = re.compile(r"॥\s*([०-९\d]+)\s*॥")
_DEV2INT = str.maketrans("०१२३४५६७८९", "0123456789")


def parse_md(parva: int) -> dict[tuple[int, int], str]:
    """(adhyaya, verse) -> full joined EN translation from the md spreads."""
    short, pdir, _ = parva_io.parva_info(parva)
    out: dict[tuple[int, int], str] = {}
    for path in sorted((pdir / "pdf_pipeline").glob("*.md")):
        cur = None
        for ln in Path(path).read_text().split("\n"):
            m = _VERSERE.search(ln)
            if m:
                cur = (int(m.group(2)), int(m.group(3)))
                out[cur] = _DAGGER.sub("", m.group(4)).strip()
                continue
            if cur is None or not ln.strip():
                continue
            if _DEV_RE.search(ln) or _SKIP_RE.search(ln):
                cur = None  # any apparatus/page marker terminates the verse block
                continue
            out[cur] = (out[cur] + " " + ln.strip()).strip()
    return out


def chapter_pages(parva: int) -> dict[int, tuple[int, int]]:
    """adhyaya -> (first_sk_page, last_sk_page) from md 'ADHYĀYA N **p**'
    headers (English page p; Sanskrit page = p-1). Chapter start = its
    minimum SK page; end = next chapter's start - 1."""
    short, pdir, _ = parva_io.parva_info(parva)
    pages_by_ch: dict[int, list[int]] = {}
    for path in sorted((pdir / "pdf_pipeline").glob("*.md")):
        for m in re.finditer(r"ADHYĀYA (\d+) \*\*(\d+)\*\*", Path(path).read_text()):
            pages_by_ch.setdefault(int(m.group(1)), []).append(int(m.group(2)) - 1)
    chs = sorted(pages_by_ch)
    out: dict[int, tuple[int, int]] = {}
    for i, a in enumerate(chs):
        start = min(pages_by_ch[a])
        end = min(pages_by_ch[chs[i + 1]]) - 1 if i + 1 < len(chs) else 10**6
        out[a] = (start, end)
    return out


def ocr_sk(parva: int, adhyaya: int, lo: int, hi: int) -> dict[int, str]:
    """Per-verse SK from the raw OCR even-page text, sliced by ॥ न ॥ markers
    within the adhyaya's page bounds. Verse n's shloka = text before marker n."""
    ocrd = parva_io.ocr_dir(parva)
    plo, phi = chapter_pages(parva).get(adhyaya, (0, 10**6))
    sk: dict[int, str] = {}
    for path in sorted(ocrd.glob("even_*.txt")):
        text = Path(path).read_text()
        for m in _PAGESPLIT.finditer(text):
            page, body = int(m.group(1)), m.group(2)
            if not (plo <= page <= phi):
                continue
            parts = _MARK.split(body)  # [pre, num, text, num, ..., post]
            for i in range(1, len(parts), 2):
                try:
                    n = int(parts[i].translate(_DEV2INT))
                except ValueError:
                    continue
                pre = parts[i - 1].strip().lstrip("#").strip()
                if not pre or _DEV_RE.search(pre) is None:
                    continue
                if lo <= n <= hi and n not in sk:
                    sk[n] = pre
        if len(sk) >= (hi - lo + 1):
            break
    return sk


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parva", type=int, required=True)
    ap.add_argument("--adhyaya", type=int, required=True)
    ap.add_argument("--lo", type=int, required=True)
    ap.add_argument("--hi", type=int, required=True)
    args = ap.parse_args()

    en = parse_md(args.parva)
    sk = ocr_sk(args.parva, args.adhyaya, args.lo, args.hi)
    con = None  # store compare is diagnostic; skip silently while a writer holds the lock
    try:
        con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    except Exception as e:
        print(f"(store compare skipped: {e})")
    missing_en, missing_sk, mismatch = [], [], []
    for v in range(args.lo, args.hi + 1):
        key = (args.adhyaya, v)
        store_en = None
        if con is not None:
            row = con.execute(
                "SELECT english FROM shlokas WHERE parva=? AND adhyaya=? AND verse=?",
                [args.parva, args.adhyaya, v],
            ).fetchone()
            store_en = (row[0] or "").strip() if row else None
        md_en = en.get(key)
        if not md_en:
            missing_en.append(v)
        elif store_en is not None and store_en and not md_en.startswith(store_en[:60]):
            mismatch.append(v)
        if v not in sk:
            missing_sk.append(v)
        print(f"=== {args.parva}.{args.adhyaya}.{v}")
        print("EN:", md_en or "MISSING-IN-MD")
        print("SK:", sk.get(v, "MISSING-IN-OCR"))
    if con is not None:
        con.close()
    print(f"\nmissing_en={missing_en} missing_sk={missing_sk} mismatch_vs_store={mismatch}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
