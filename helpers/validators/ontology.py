#!/usr/bin/env python3
"""Controlled vocabularies for the OKF ontology and roster drift check.

Live truth for vocabularies lives in code (this module + helpers/parva_io.py):
  - PARVA_REGISTRY in helpers/parva_io.py (18 parvas)
  - NODE_TYPES / EDGE_TYPES / SECTION_KINDS / CITATION_KINDS / APPARATUS_KINDS here
The JSON schemas under doc/okf/ and the rosters in doc/okf/ontology.md must
match these registries; static_checks.py enforces the match.
"""
from __future__ import annotations

import re

NODE_TYPES = (
    "parva",
    "upaparva",
    "adhyaya",
    "verse",
    "shloka_chunk",
    "story",
    "story_section",
    "apparatus_note",
    "judge_verdict",
)

EDGE_TYPES = (
    "contains",
    "renders",
    "cites",
    "quotes",
    "cross_references",
    "variant_of",
    "has_apparatus",
    "reviewed_by",
)

SECTION_KINDS = (
    "storyline",
    "translation",
    "what_happens",
    "word_by_word",
    "imagery",
    "human_moment",
    "significance",
    "story_analysis",
    "recension",
    "resonance",
    "pipeline",
    "other",
)

CITATION_KINDS = ("primary", "quoted", "claim")
APPARATUS_KINDS = ("chapter", "spread", "commentary")

ROSTER_NAMES = (
    "parva_names",
    "upaparva_names",
    "node_types",
    "edge_types",
    "section_kinds",
    "citation_kinds",
    "apparatus_kinds",
)

_VERSE_HEAD_RE = re.compile(r"^(?:\d+\.\d+\.\d+\b|\d+\s*[–-]\s*\d+\s*—)")


def classify_section_kind(heading: str) -> str:
    """Map a story heading to the controlled section_kind vocabulary.

    Per-verse render blocks (headings carrying a verse range) are classified
    as `translation` because the controlled vocabulary has no separate
    `verse` kind and translation is their primary rendered text.
    """
    h = heading.strip()
    low = h.lower()
    if low.startswith("storyline"):
        return "storyline"
    if low.startswith("translation"):
        return "translation"
    if low.startswith("what happens"):
        return "what_happens"
    if low.startswith("word-by-word") or low.startswith("word by word"):
        return "word_by_word"
    if low.startswith("imagery") or low.startswith("craft"):
        return "imagery"
    if low.startswith("the human moment") or low.startswith("human moment"):
        return "human_moment"
    if low.startswith("significance"):
        return "significance"
    if low.startswith(
        (
            "story analysis",
            "the arc",
            "arc,",
            "character studies",
            "characters",
            "themes",
            "what comes next",
        )
    ):
        return "story_analysis"
    if low.startswith("recension"):
        return "recension"
    if "resonance" in low:
        return "resonance"
    if low.startswith("pipeline"):
        return "pipeline"
    if _VERSE_HEAD_RE.match(h):
        return "translation"
    return "other"


_ROSTER_RE = re.compile(
    r"<!--\s*roster:\s*([a-z_]+)\s*-->(.*?)<!--\s*/roster:\s*\1\s*-->",
    re.S,
)


def parse_rosters(text: str) -> dict[str, list[str]]:
    """Extract `<!-- roster: name -->` blocks as ordered backticked tokens."""
    out: dict[str, list[str]] = {}
    for m in _ROSTER_RE.finditer(text):
        name = m.group(1)
        tokens = re.findall(r"`([^`]+)`", m.group(2))
        out[name] = [t.strip() for t in tokens if t.strip()]
    return out
