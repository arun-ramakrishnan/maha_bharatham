#!/usr/bin/env python3
"""Append the missing Story Analysis block set to thin astika renders.

Files whose per-verse apparatus is intact but which end without the Story
Analysis block get a full block appended before the Recension note:
prose retelling, arc scene list, character studies, themes, what-comes-next.
Arc beats are generated from the file's own verse headings; the other
sections come from backfill_sa_data.SA (written from each file's Storyline).

Usage: backfill_sa.py --dry-run | --apply [file.md ...]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io
from backfill_sa_data import SA

HEAD_RE = __import__("re").compile(r"^## (\d+\.\d+\.\d+) — (.+?)(?: \[[^\]]+\])?$", __import__("re").M)


def arc_scenes(heads, per=5):
    lines = []
    for n, i in enumerate(range(0, len(heads), per), 1):
        chunk = heads[i:i + per]
        span = (chunk[0][0] if len(chunk) == 1 else f"{chunk[0][0]}–{chunk[-1][0]}")
        beats = "; ".join(t.strip().rstrip(".") for _v, t in chunk[:3])
        lines.append(f"{n}. **{span}** — {beats}.")
    return lines


def block(stem, text):
    retelling, chars, themes, nxt = SA[stem]
    heads = HEAD_RE.findall(text)
    out = ["## Story Analysis", "", retelling, "",
           "### The arc, scene by scene", ""]
    out += arc_scenes(heads)
    out += ["", "### Character studies", ""]
    out += [f"- {c}" for c in chars]
    out += ["", "### Themes", ""]
    out += [f"- {t}" for t in themes]
    out += ["", f"**What comes next:** {nxt}", ""]
    return "\n".join(out)


def process(path, apply):
    stem = path.stem
    if stem not in SA:
        return "skip (no synthesis)"
    text = path.read_text(encoding="utf-8")
    if "## Story Analysis" in text:
        return "already has Story Analysis"
    b = block(stem, text)
    import re
    m = re.search(r"^\*\*Recension note", text, re.M) or re.search(r"^### Recension note", text, re.M)
    if m:
        text = text[:m.start()] + "---\n\n" + b + "\n" + text[m.start():]
    else:
        text = text.rstrip("\n") + "\n\n---\n\n" + b
    if apply:
        path.write_text(text, encoding="utf-8")
    return "APPLIED" if apply else "would append SA"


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
        paths = sorted(p for p in (pdir / "stories").glob("astika_*.md"))
    for p in paths:
        r = process(p, args.apply)
        if r.startswith("skip") or r.startswith("already"):
            continue
        print(f"{r}: {p.name}")


if __name__ == "__main__":
    main()
