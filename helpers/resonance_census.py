#!/usr/bin/env python3
"""resonance_census: format census of Embedding-confirmed resonances sections.

Classifies every story file's resonances section using the SAME
classifier as the story_check gate (helpers/story_check.resonance_format):
sim | deferred | arrow | prose | missing. Replaces ad-hoc session
censuses, whose stub-based counting reported pre-sim prose/arrow
sections as 'filled' (the Sabha 167 lacuna, defect D11 in
doc/improvements/proposals/defect_classes_2026_12_25.md).

Usage:
  resonance_census.py                # per-parva counts, all parvas
  resonance_census.py --parva 2      # one parva (parva number or dir fragment)
  resonance_census.py --list prose   # stems in a class (one per line)
  resonance_census.py --strict       # exit 1 if any arrow/prose/missing
                                     # (deferred is a legal explicit state)

Exit codes: 0 ok (clean under --strict), 1 lacuna classes present
(--strict) or usage error, 2 no story files matched.
"""
import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402
import story_check as sc  # noqa: E402

ROOT = parva_io.ROOT
CLASSES = ("sim", "deferred", "arrow", "prose", "missing")
LACUNA = ("arrow", "prose", "missing")


def discover(parva_filter=None):
    """(parva_number, path) for every story file, optionally one parva."""
    out = []
    for p in sorted(ROOT.glob("Parvas/*_Parva/stories/*.md")):
        if p.name == "COVERAGE.md":
            continue
        parva = 0
        for n in sorted(parva_io.PARVA_MAP):
            try:
                _short, _dir, _db = parva_io.parva_info(n)
            except KeyError:
                continue
            if p.parent.parent.name == _dir.name:
                parva = n
                break
        if parva_filter is not None and parva != parva_filter:
            continue
        out.append((parva, p))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--parva", type=int, default=None,
                    help="restrict to one parva number")
    ap.add_argument("--list", choices=CLASSES, default=None,
                    help="print stems of this class, one per line")
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 if any arrow/prose/missing section exists")
    args = ap.parse_args()

    files = discover(args.parva)
    if not files:
        print("no story files matched", file=sys.stderr)
        return 2

    per_parva = defaultdict(Counter)
    listed = []
    for parva, path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        cls = sc.resonance_format(text)
        per_parva[parva][cls] += 1
        per_parva[parva]["total"] += 1
        if args.list and cls == args.list:
            listed.append(path.stem)

    if args.list:
        print("\n".join(listed))
        return 0

    total = Counter()
    for parva in sorted(per_parva):
        c = per_parva[parva]
        total.update(c)
        name = parva_io.parva_info(parva)[0] if parva else "?"
        cells = " ".join(f"{k}={c.get(k, 0)}" for k in CLASSES)
        print(f"parva {parva} ({name}): total={c['total']} {cells}")
    cells = " ".join(f"{k}={total.get(k, 0)}" for k in CLASSES)
    print(f"ALL: total={total['total']} {cells}")

    lacuna = sum(total.get(k, 0) for k in LACUNA)
    if args.strict and lacuna:
        print(f"strict: {lacuna} lacuna section(s) (arrow/prose/missing)",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
