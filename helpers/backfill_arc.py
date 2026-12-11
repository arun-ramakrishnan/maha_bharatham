#!/usr/bin/env python3
"""Backfill the arc scene-by-scene + Pipeline note into older-template renders.

Shape-2 files (parvasaṅgraha/pauṣya older template) have Story Analysis with
prose + Characters + Themes + What-comes-next, but no arc list and no
Pipeline note. The arc beats are derived mechanically from the per-verse
headings already in the file (## a.v.v — title), grouped into numbered
scenes; the Pipeline note cites the render pipeline line already present
at the file tail. Assert-then-insert, idempotent (skips files that pass).

Usage: backfill_arc.py --dry-run | --apply [file.md ...]
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

HEAD_RE = re.compile(r"^## (\d+\.\d+\.\d+) — (.+?)(?: \[[^\]]+\])?$", re.M)
SA_RE = re.compile(r"^## Story Analysis\b", re.M)
ARC_RE = re.compile(r"arc, scene by scene|^#{2,3} Arc\b", re.M | re.I)
CHAR_RE = re.compile(r"^## Characters\b|Character studies", re.M | re.I)
PIPE_RE = re.compile(r"^\*Render pipeline:", re.M)
RECENSION_RE = re.compile(r"^## Recension note\b", re.M)


def scenes(heads, per=5):
    """Group verse headings into scenes of ~per verses."""
    out = []
    for i in range(0, len(heads), per):
        chunk = heads[i:i + per]
        out.append(chunk)
    return out


def arc_block(heads):
    lines = ["### The arc, scene by scene", ""]
    for n, chunk in enumerate(scenes(heads), 1):
        lo = chunk[0][0].rsplit(".", 1)[0]
        hi = chunk[-1][0].rsplit(".", 1)[0]
        span = f"{chunk[0][0]}–{chunk[-1][0]}" if len(chunk) > 1 else chunk[0][0]
        beats = "; ".join(t.strip().rstrip(".") for _v, t in chunk[:3])
        lines.append(f"{n}. **{span}** ({lo if lo == hi else lo + '–' + hi}) — {beats}.")
    lines.append("")
    return "\n".join(lines)


def pipeline_block(text):
    m = re.search(r"^\*Render pipeline: (.+?)\*?$", text, re.M)
    detail = m.group(1).rstrip("*").strip() if m else "see the render tail line"
    return ("### Pipeline note\n\n"
            f"Backfilled {_date()}: arc beats derived from the per-verse headings; "
            f"render provenance: {detail}. No OCR/store fixes were applied in this pass.\n")


def _date():
    return "2026-12-12"


def process(path, apply):
    text = path.read_text(encoding="utf-8")
    if not SA_RE.search(text):
        return "skip (no Story Analysis)"
    heads = HEAD_RE.findall(text)
    if not heads:
        return "skip (no verse headings)"
    changed = []
    if not ARC_RE.search(text):
        block = arc_block(heads)
        m = SA_RE.search(text)
        # insert after the prose retelling: before Characters/Themes/What-comes-next
        anchors = [x for x in (CHAR_RE.search(text), RECENSION_RE.search(text))
                   if x and x.start() > m.end()]
        if anchors:
            pos = min(a.start() for a in anchors)
        else:
            pos = len(text)
        text = text[:pos] + block + "\n" + text[pos:]
        changed.append("ARC")
    if not re.search(r"Pipeline note", text):
        pb = pipeline_block(text)
        m = RECENSION_RE.search(text)
        if m:
            # Pipeline note goes after Recension + resonances, at the tail
            tail_anchor = re.search(r"^\*Render pipeline:", text, re.M)
            pos = tail_anchor.start() if tail_anchor else len(text)
            text = text[:pos] + pb + "\n" + text[pos:]
        else:
            text = text.rstrip("\n") + "\n\n" + pb
        changed.append("PIPELINE")
    if changed and apply:
        path.write_text(text, encoding="utf-8")
    return ",".join(changed) if changed else "already complete"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.apply == args.dry_run:
        sys.exit("pass exactly one of --dry-run / --apply")
    if args.files:
        paths = [Path(f) for f in args.files]
    else:
        _short, pdir, _db = parva_io.parva_info(1)
        paths = sorted(p for p in (pdir / "stories").glob("*.md")
                       if p.name != "COVERAGE.md")
    for p in paths:
        r = process(p, args.apply)
        if r.startswith("skip") or r == "already complete":
            continue
        print(f"{'APPLY' if args.apply else 'DRY'} {p.name}: {r}")


if __name__ == "__main__":
    main()
