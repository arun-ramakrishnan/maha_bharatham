#!/usr/bin/env python3
"""Extract full per-verse text (EN + SK) for a shloka range.

EN: joined from the pdf_pipeline md spreads (full translations — the
store `english` column carries only the first printed line per verse,
truncation bug found 2026-12-07).
SK: per-verse Devanagari from the raw OCR even-page text, sliced by
KM ॥ न ॥ markers within the adhyaya's page bounds (store `sanskrit`
is page-glued and misaligned in KM/BORI annex zones).

GATING (2026-12-09): this tool is the render's last checkpoint, so it
fails instead of reporting.
  * Preflight — the cheap store census (`null / fragment / multi_marker /
    dup_groups`) for `--parva` is compared to doc/ingest_baseline.json
    before anything is extracted; a regressed store refuses to render.
    `--no-preflight` skips it (diagnostics only).
  * Gaps — exit 1 when the range has `missing_en`, `missing_sk` or a
    `mismatch_vs_store`; `--allow-gaps '<reason>'` exits 0 and the reason
    belongs in the Pipeline note (doc/procedures/story_render.md §6).

Usage:
  .venv/bin/python3 helpers/render_extract.py --parva 1 --adhyaya 7 --lo 1 --hi 20
  .venv/bin/python3 helpers/render_extract.py --parva 3 --preflight-only
"""
import argparse
import contextlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import duckdb
import ingest_check
import parva_io
import verse_md

_DEV_RE = verse_md.DEVANAGARI
# verse key may carry speaker attribution inside the bold:
#   **[1.85.10] Aṣṭaka said:** text...   or   **[1.85.9]** text...
_VERSERE = verse_md.VERSE_KEY
# verse keys can carry a footnote-junk prefix (_†_ ) from the previous verse's
# apparatus spilling onto the line — strip it; the key is still the anchor
_DAGGER = verse_md.DAGGER
_PAGESPLIT = re.compile(r"===== PDF page (\d+) =====\n(.*?)(?====== PDF page|\Z)", re.DOTALL)
_MARK = re.compile(r"॥\s*([०-९\d]+)\s*॥")
_DEV2INT = str.maketrans("०१२३४५६७८९", "0123456789")


def _store_body(s: str | None) -> str:
    """Store `english` carries the `**[1.1.1]**` key prefix, the md spread does
    not — compare bodies. Without this every verse reports a mismatch."""
    m = _VERSERE.search(s or "")
    return (m.group(4) if m else (s or "")).strip()


def parse_md(parva: int) -> dict[tuple[int, int], str]:
    """(adhyaya, verse) -> full joined EN translation from the md spreads."""
    _short, pdir, _ = parva_io.parva_info(parva)
    out: dict[tuple[int, int], str] = {}
    for path in sorted((pdir / "pdf_pipeline").glob("*.md")):
        out.update(verse_md.parse_verse_md(path.read_text(encoding="utf-8")))
    return out


def chapter_pages(parva: int) -> dict[int, tuple[int, int]]:
    """adhyaya -> (first_sk_page, last_sk_page) from md 'ADHYĀYA N **p**'
    headers (English page p; Sanskrit page = p-1). Chapter start = its
    minimum SK page; end = next chapter's start - 1."""
    _short, pdir, _ = parva_io.parva_info(parva)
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


def preflight(parva: int) -> int:
    """Store census gate for `parva` (0 = every baselined parva).

    Cheap by construction: pure store SQL through `ingest_check.store_counts`
    — the OCR page scan and `marker_lost` classification stay in
    `make ingest-check`, which is the deep census. Guarding HERE is the
    point: a regressed store silently becomes a gap in the rendered
    markdown, and the render is what gets published.
    """
    base_path = ingest_check.DEFAULT_BASELINE
    if not base_path.exists():
        print(f"preflight: no baseline at {base_path} — skipped", file=sys.stderr)
        return 0
    base = json.loads(base_path.read_text())
    parvas = sorted(int(p) for p in base if str(p).isdigit()) if parva == 0 else [parva]
    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    rc = 0
    try:
        for p in parvas:
            b = base.get(str(p))
            if not b:
                print(f"preflight: parva {p} has no baseline entry — skipped", file=sys.stderr)
                continue
            out = ingest_check.store_counts(ingest_check.fetch_rows(con, p))
            if "english_prefix" in b:
                fid, _sample = ingest_check.english_fidelity(
                    ingest_check.fetch_english_rows(con, p),
                    ingest_check.md_english(p),
                )
                out.update(fid)
            worse = ingest_check.regressed(b, out)
            if worse:
                rc = 1
                print(f"preflight: parva {p} REGRESSED vs baseline — " + ", ".join(worse),
                      file=sys.stderr)
            else:
                print(f"preflight: parva {p} at/under baseline ("
                      + " ".join(f"{k}={out[k]}" for k in ingest_check.GATED if k in out) + ")")
    finally:
        con.close()
    if rc:
        print("preflight: fix the store before rendering (make ingest-check for the full "
              "census; doc/procedures/parva_parse.md §4.7)", file=sys.stderr)
    return rc


def _tee(path: Path):
    """Tee stdout into `path` (lane staging keeps the console output)."""
    class _Tee:
        def __init__(self, *streams):
            self.streams = streams

        def write(self, s):
            for st in self.streams:
                st.write(s)
            return len(s)

        def flush(self):
            for st in self.streams:
                st.flush()

    fh = path.open("w", encoding="utf-8")
    return fh, contextlib.redirect_stdout(_Tee(sys.stdout, fh))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parva", type=int, required=True)
    ap.add_argument("--adhyaya", type=int)
    ap.add_argument("--lo", type=int)
    ap.add_argument("--hi", type=int)
    ap.add_argument("--preflight-only", action="store_true",
                    help="run the store census gate and exit")
    ap.add_argument("--no-preflight", action="store_true",
                    help="skip the store census gate (diagnostics only)")
    ap.add_argument("--allow-gaps", metavar="REASON",
                    help="exit 0 despite gaps; record REASON in the Pipeline note")
    ap.add_argument("--outdir", type=Path, metavar="DIR",
                    help="also write the extract to DIR/<parva>_<adhyaya>_<lo>-<hi>.txt "
                         "(lane staging: hand lanes self-contained extracts)")
    args = ap.parse_args()

    if args.outdir:
        args.outdir.mkdir(parents=True, exist_ok=True)
        out = args.outdir / f"{args.parva}_{args.adhyaya or 'x'}_{args.lo or 0}-{args.hi or 0}.txt"
        fh, ctx = _tee(out)
        with ctx:
            rc = _run(ap, args)
        fh.close()
        print(f"extract: {out}")
        return rc
    return _run(ap, args)


def _run(ap, args) -> int:

    if args.preflight_only:
        return preflight(args.parva)
    if args.adhyaya is None or args.lo is None or args.hi is None:
        ap.error("--adhyaya, --lo and --hi are required (or use --preflight-only)")
    if not args.no_preflight:
        rc = preflight(args.parva)
        if rc:
            return rc

    en = parse_md(args.parva)
    sk = ocr_sk(args.parva, args.adhyaya, args.lo, args.hi)
    con = None  # store compare is diagnostic; skip silently while a writer holds the lock
    try:
        con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    except duckdb.Error as e:
        print(f"(store compare skipped: {e})")
    missing_en, missing_sk, mismatch, gloss_bad = [], [], [], []
    for v in range(args.lo, args.hi + 1):
        key = (args.adhyaya, v)
        store_en = None
        store_sk = None
        if con is not None:
            row = con.execute(
                "SELECT english, sanskrit FROM shlokas WHERE parva=? AND adhyaya=? AND verse=?",
                [args.parva, args.adhyaya, v],
            ).fetchone()
            if row:
                store_en = _store_body(row[0])
                store_sk = row[1]
        md_en = en.get(key)
        if not md_en:
            missing_en.append(v)
        elif store_en is not None and store_en and not md_en.startswith(store_en[:60]):
            mismatch.append(v)
        if v not in sk:
            missing_sk.append(v)
        gl_st, gl = (None, [])
        if store_sk and store_en is not None:
            gl_st, gl = ingest_check.gloss_flag(store_sk, row[0] if row else "")
        print(f"=== {args.parva}.{args.adhyaya}.{v}")
        print("EN:", md_en or "MISSING-IN-MD")
        print("SK:", sk.get(v, "MISSING-IN-OCR"))
        if gl_st == "mismatch":
            gloss_bad.append(v)
            print(f"GL: MISMATCH (store cell lacks its english gloss "
                  f"{[g[:30] for g in gl[:2]]} — OCR error or EN↔SK shift; "
                  f"see gloss review list)")
    if con is not None:
        con.close()
    print(f"\nmissing_en={missing_en} missing_sk={missing_sk} "
          f"mismatch_vs_store={mismatch} gloss_mismatch={gloss_bad}")
    gaps = []
    if missing_en:
        gaps.append(f"missing_en={missing_en}")
    if missing_sk:
        gaps.append(f"missing_sk={missing_sk}")
    if mismatch:
        gaps.append(f"mismatch_vs_store={mismatch}")
    if gloss_bad:
        gaps.append(f"gloss_mismatch={gloss_bad}")
    if not gaps:
        print("gaps: none")
        return 0
    if args.allow_gaps:
        print(f"GAPS (allowed: {args.allow_gaps}) — " + ", ".join(gaps))
        return 0
    print("GAPS — incomplete render: " + ", ".join(gaps), file=sys.stderr)
    print("  recover the text and re-run, or pass --allow-gaps '<reason>' and record "
          "the reason in the Pipeline note (doc/procedures/story_render.md §6)",
          file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())