#!/usr/bin/env python3
"""story_nav: idempotent reading-chain nav for the story renders on disk.

Inserts a `> **Chain:**` line under each render's H1 linking prev/next
renders in COVERAGE.md order, so files read independently still show
where they sit in the sequential backfill. Also wires the contract into
future renders (see doc/procedures/story_render.md).

Usage:
  story_nav.py --check    # list renders missing the Chain line
  story_nav.py --apply    # insert missing Chain lines (idempotent)
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

ROOT = parva_io.ROOT
COVERAGE = ROOT / "Parvas" / "Adi_Parva" / "stories" / "COVERAGE.md"
STORIES = ROOT / "Parvas" / "Adi_Parva" / "stories"

THREADS = {
    "anukramanika": "Anukramaṇikāparva",
    "parvasangraha": "Parvasaṅgrahaparva",
    "poushya": "Pauṣyaparva",
    "pauloma": "Paulomaparva",
    "astika": "Āstīkaparva",
    "sambhava": "Saṃbhavaparva",
}

ROW_RE = re.compile(r"^\|\s*([0-9.]+–[0-9.]+)\s*\|\s*[✅⏳⚠️]\s*\|\s*(\S+\.md)\s*\|$")


def coverage_order():
    """[(range, filename)] in COVERAGE.md order — done renders only (⏳
    pending rows have no file and must not become dead nav links)."""
    rows = []
    for line in COVERAGE.read_text().splitlines():
        m = ROW_RE.match(line)
        if m and (STORIES / m.group(2)).exists():
            rows.append((m.group(1), m.group(2)))
    return rows


def chain_line(idx, rows):
    rng, fname = rows[idx]
    parts = []
    if idx > 0:
        prng, pfile = rows[idx - 1]
        parts.append(f"[« {prng}]({pfile})")
    parts.append(f"**{rng}**")
    if idx < len(rows) - 1:
        nrng, nfile = rows[idx + 1]
        parts.append(f"[{nrng} »]({nfile})")
    parts.append(f"thread: {THREADS.get(fname.split('_')[0], 'Adi Parva')}")
    return "> **Chain:** " + " · ".join(parts) + "\n"


def process(apply, force=False):
    rows = coverage_order()  # existing renders only
    missing, added = [], 0
    for idx, (rng, fname) in enumerate(rows):
        path = STORIES / fname
        lines = path.read_text().splitlines(keepends=True)
        if len(lines) > 1 and "**Chain:**" in lines[1] and not force:
            continue  # idempotent: nav already present
        nav = chain_line(idx, rows)
        if len(lines) > 1 and "**Chain:**" in lines[1]:
            lines[1] = nav  # --force: regenerate stale links
        elif len(lines) > 1 and lines[1].strip() == "":
            lines.insert(1, nav)
        else:
            lines.insert(1, "\n" + nav)
        missing.append(fname)
        if apply:
            path.write_text("".join(lines))
            added += 1
    return missing, added


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--force", action="store_true", help="regenerate existing Chain lines")
    args = ap.parse_args()
    if not (args.check or args.apply):
        ap.print_help()
        return 2
    missing, added = process(args.apply, force=args.force)
    if args.apply:
        print(f"added: {added}")
        missing, _ = process(False)  # recheck after apply
    print(f"renders missing Chain: {len(missing)}{'' if not missing else ' → ' + ', '.join(missing[:5]) + (' …' if len(missing) > 5 else '')}")
    return 0 if not missing else 1


if __name__ == "__main__":
    sys.exit(main())
