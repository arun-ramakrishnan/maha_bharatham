#!/usr/bin/env python3
"""One-off, idempotent heading normalization for legacy story files.

Converts legacy bold/level-2 Recension/Pipeline notes into the locked H3
headings (`### Recension Note`, `### Pipeline Note`) expected by
static_checks.check_heading_discipline. Sanskrit speaker lines that a render
emitted as H2 headings (`## वैशंपायन उवाच।`) become blockquotes, the form the
well-formed files use. Usage: --apply (dry-run default).
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_LEVEL_RE = re.compile(
    r"^##\s+(Recension|Pipeline)\s+note\s*$", re.I | re.M
)
_BOLD_RE = re.compile(
    r"^\*\*(Recension|Pipeline)\s+note([^*]*?)\*\*:?\s*(.*)$", re.I | re.M
)
# An H2 made only of Devanagari and ending in a danda is a speaker line
# ("X said:"), never a section title. Shared with static_checks (check 4).
SPEAKER_H2_RE = re.compile(r"^## ([\u0900-\u097F][\u0900-\u097F \t]*।)[ \t]*$", re.M)


def normalize(text: str) -> str:
    def level_sub(m: re.Match) -> str:
        kind = "Recension" if m.group(1).lower() == "recension" else "Pipeline"
        return f"### {kind} Note"

    text = _LEVEL_RE.sub(level_sub, text)

    def bold_sub(m: re.Match) -> str:
        kind = "Recension" if m.group(1).lower() == "recension" else "Pipeline"
        extra = m.group(2).strip().rstrip(":").strip()
        rest = m.group(3).strip()
        head = f"### {kind} Note" + (f" {extra}" if extra else "")
        return f"{head}\n\n{rest}" if rest else head

    text = _BOLD_RE.sub(bold_sub, text)
    return SPEAKER_H2_RE.sub(lambda m: f"> {m.group(1)}", text)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    changed = []
    for p in sorted(ROOT.glob("Parvas/*/stories/*.md")):
        if p.name == "COVERAGE.md":
            continue
        if p.name == "svayamvara_1_215_1-20.md":
            continue
        text = p.read_text(encoding="utf-8")
        new = normalize(text)
        if new != text:
            changed.append(p)
            if args.apply:
                p.write_text(new, encoding="utf-8")
    typo = ROOT / "Parvas/Adi_Parva/stories/svayamvara_1_215_1-20.md"
    if typo.exists():
        text = typo.read_text(encoding="utf-8")
        new = text.replace("[Svayaṃvarpara]", "[Svayaṃvaraparva]")
        if new != text:
            changed.append(typo)
            if args.apply:
                typo.write_text(new, encoding="utf-8")
    verb = "normalized" if args.apply else "would change"
    print(f"{verb}: {len(changed)} files")
    for p in changed:
        print(f"  {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
