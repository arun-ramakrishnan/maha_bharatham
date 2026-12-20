"""Shared markdown verse-block rules for ingest and render extraction.

The Vana saturation defect came from two readers of the same pdf_pipeline
markdown disagreeing about where a verse's English translation ends.
Keep the marker/stop rules here so ingest (`normalize_verses.py`) and render
extraction (`render_extract.py`) cannot drift again.
"""
from __future__ import annotations

import re

VERSE_TAG = re.compile(r"\[(\d+)\.(\d+)\.(\d+)(?:[–\-](\d+))?\]")
BORI_TAG = re.compile(r"\[BORI CE (\d+)\.(\d+)\.(\d+)(?:[–\-](\d+))?\]")
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
# Printed verse key anchor used by render_extract, e.g. **[3.38.18]** or
# **[1.85.10] Aṣṭaka said:**; the tag can be preceded by a dagger footnote.
VERSE_KEY = re.compile(r"\*\*\[(\d+)\.(\d+)\.(\d+)\]\s*[^*]*\*\* ?(.*)")
DAGGER = re.compile(r"^(?:_†_\s*)+")

# A continuation line belongs to the current verse unless it is a new
# structural marker, apparatus/Sanskrit line, or page/image runner.
CONTINUATION_STOP = re.compile(
    r"^(?:!\[\[|_?\s*\[BORI|Textual|Spread|COMMENTARY|ADHYĀYA|PARVA I|श्रीम|"
    r"\*\*_Thus ends|पाठ्यान्तराणि|#|\d+$|\*\*\d+\*\*$)"
)


def stops_continuation(line: str) -> bool:
    """True when `line` terminates the current verse's English block."""
    s = line.strip()
    if not s:
        return False
    if CONTINUATION_STOP.search(s):
        return True
    return bool(DEVANAGARI.search(s))


def parse_verse_md(text: str) -> dict[tuple[int, int], str]:
    """Join one pdf_pipeline markdown text into (adhyaya, verse) -> English.

    Mirrors the render-side contract: a tagged line starts the block;
    following non-empty, non-apparatus lines continue it; a Devanagari or
    structural line terminates it.
    """
    out: dict[tuple[int, int], str] = {}
    cur: tuple[int, int] | None = None
    for ln in text.split("\n"):
        m = VERSE_KEY.search(ln)
        if m:
            cur = (int(m.group(2)), int(m.group(3)))
            out[cur] = DAGGER.sub("", m.group(4)).strip()
            continue
        if cur is None or not ln.strip():
            continue
        if stops_continuation(ln):
            cur = None
            continue
        out[cur] = (out[cur] + " " + ln.strip()).strip()
    return out
