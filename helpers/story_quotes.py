#!/usr/bin/env python3
"""Shared parser/comparator for verse blockquotes in story renders.

Used by both `helpers/render_resync.py` (audit/resync) and
`helpers/validators/static_checks.py` (verbatim spot-audit), so both gates
interpret blockquote groups the same way.

Handles the legacy Adi render shapes:
  - one blockquote line per verse (with or without a `॥ n ॥` marker);
  - several consecutive `> verse ... ॥ n ॥` lines under one range heading;
  - speaker lines (`सौतिरुवाच।`, `भीम उवाच।`) and apparatus placards
    (`[BORI CE ...]`, `$$[ B O R I ... ]$$`, `[Kumbhakonam Vulgate only]`,
    colophon/page headers) interleaved with verse lines.

Verse text comparison is exact after stripping the trailing `॥ n ॥` marker
and surrounding whitespace; no OCR glyph normalization is hidden here.
"""
from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import json
import re
from pathlib import Path

HEADING_RE = re.compile(r"^## (\d+)\.(\d+)\.(\d+)(?:\s*[–-]\s*(\d+))?(?:\s|$)")
MARKER_SUFFIX_RE = re.compile(r"\s*॥\s*([०-९0-9]+)\s*॥\s*$")
# Devanagari letters/signs excluding danda (U+0964) and double danda (U+0965).
_DEV = "[\u0900-\u0963\u0966-\u097F]"
SPEAKER_PREFIX_RE = re.compile(
    rf"^{_DEV}+(?:\s+{_DEV}+)*?\s*(?:उवाच|ऊचुः|वाच)।\s*"
)
APPARATUS_PREFIXES = (
    "[",
    "(",
    "$$",
    "_",
    "## ",
    "MISSING-IN-OCR",
    "श्रीमन्महाभारते",
    "॥ श्रीमन्महाभारते",
)
_TRANSLATION = str.maketrans("०१२३४५६७८९", "0123456789")
EXCEPTIONS_FILENAME = "story_quote_exceptions.json"


@dataclass(frozen=True)
class VerseQuote:
    """One verse line found in a story render's blockquote."""

    line_no: int  # 0-based line index in the parsed markdown body
    parva: int
    adhyaya: int
    verse: int
    text: str
    heading_verse_start: int
    heading_verse_end: int
    marked_verse: int | None

    @property
    def key(self) -> tuple[int, int, int]:
        return (self.parva, self.adhyaya, self.verse)


def devanagari_number(text: str) -> int:
    return int(text.translate(_TRANSLATION))


def marker_verse(text: str) -> int | None:
    """Return the trailing `॥ n ॥` verse number, or None."""
    m = MARKER_SUFFIX_RE.search(text.strip())
    if not m:
        return None
    return devanagari_number(m.group(1))


def flatten_verse(text: str) -> str:
    """Collapse line wrapping/whitespace runs to single spaces, keeping marker."""
    return re.sub(r"\s+", " ", text.strip()).strip()


def normalize_verse(text: str) -> str:
    """Strip trailing verse marker and collapse whitespace (no OCR edits)."""
    return flatten_verse(MARKER_SUFFIX_RE.sub("", text.strip()))


def quote_matches_store(quote: str, store: str) -> bool:
    return normalize_verse(quote) == normalize_verse(store)


def _is_apparatus(body: str) -> bool:
    return body.startswith(APPARATUS_PREFIXES)


def _alignment_key(text: str) -> str:
    """Coarse key used only to place an unmarked quote on its verse."""
    body = normalize_verse(text)
    m = SPEAKER_PREFIX_RE.match(body)
    if m:
        body = body[m.end() :]
    return re.sub(r"[\s।|0-9०-९*]+", "", body)


def _pick_unmarked_verse(
    body: str,
    seq: int,
    parva: int,
    adhyaya: int,
    v_start: int,
    v_end: int,
    cells: dict[tuple[int, int, int], str] | None,
) -> int:
    """Place an unmarked legacy line; content disambiguates skipped verses."""
    if not cells:
        return seq
    target = _alignment_key(body)
    if not target:
        return seq
    best_v = seq
    best_score = -1.0
    seq_score = -1.0
    for v in range(v_start, v_end + 1):
        store = (cells.get((parva, adhyaya, v)) or "").strip()
        if not store:
            continue
        score = SequenceMatcher(None, target, _alignment_key(store)).ratio()
        if v == seq:
            seq_score = score
        if score > best_score:
            best_score, best_v = score, v
    if best_v == seq:
        return seq
    if best_score >= 0.90 and (seq_score < 0 or best_score - seq_score >= 0.15):
        return best_v
    return seq


def parse_story_quotes(
    text: str,
    cells: dict[tuple[int, int, int], str] | None = None,
) -> list[VerseQuote]:
    """Parse every verse blockquote line under numbered `## p.a.v` headings.

    When ``cells`` is provided, unmarked legacy lines can be matched to the
    heading's store range by content, so a missing/plain-text verse does not
    shift every later unmarked quote in the section.
    """
    lines = text.splitlines()
    out: list[VerseQuote] = []
    i = 0
    while i < len(lines):
        m = HEADING_RE.match(lines[i])
        if not m:
            i += 1
            continue
        parva, adhyaya, v_start = int(m.group(1)), int(m.group(2)), int(m.group(3))
        v_end = int(m.group(4)) if m.group(4) else v_start
        j = i + 1
        seq = v_start
        while j < len(lines) and not lines[j].startswith("## "):
            if not lines[j].startswith(">"):
                j += 1
                continue
            group: list[tuple[int, str]] = []
            while j < len(lines) and lines[j].startswith(">"):
                body = lines[j][1:].strip()
                if body and not body.startswith("**"):
                    group.append((j, body))
                j += 1
            for line_no, body in group:
                if _is_apparatus(body):
                    continue
                # Standalone speaker labels (`X उवाच।` / `X ऊचुः।`) are not
                # verse cells; a speaker prefix attached to verse text IS part
                # of the store cell and is kept verbatim for comparison.
                speaker = SPEAKER_PREFIX_RE.match(body)
                if speaker and not body[speaker.end() :].strip():
                    continue
                marked = marker_verse(body)
                if marked is not None:
                    verse = marked
                else:
                    verse = _pick_unmarked_verse(
                        body, seq, parva, adhyaya, v_start, v_end, cells
                    )
                seq = verse + 1
                out.append(
                    VerseQuote(
                        line_no=line_no,
                        parva=parva,
                        adhyaya=adhyaya,
                        verse=verse,
                        text=body,
                        heading_verse_start=v_start,
                        heading_verse_end=v_end,
                        marked_verse=marked,
                    )
                )
        i = j
    return out


@dataclass(frozen=True)
class QuoteException:
    """A documented printed render reading that intentionally differs from store."""

    printed_render: str  # normalized render text (marker stripped)
    store: str  # normalized store text the exception was reviewed against
    reason: str


def load_story_quote_exceptions(stories_dir: Path) -> dict[tuple[str, tuple[int, int, int]], QuoteException]:
    """Load optional per-parva `story_quote_exceptions.json` beside stories/."""
    path = Path(stories_dir).parent / EXCEPTIONS_FILENAME
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"unreadable quote exception manifest {path}: {exc}") from exc
    out: dict[tuple[str, tuple[int, int, int]], QuoteException] = {}
    for idx, entry in enumerate(data.get("exceptions", [])):
        try:
            filename = entry["file"]
            parva, adhyaya, verse = (int(x) for x in str(entry["verse"]).split("."))
            printed_render = normalize_verse(entry["printed_render"])
            store = normalize_verse(entry["store"])
            reason = str(entry.get("reason", "")).strip()
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"malformed quote exception #{idx + 1} in {path}: {exc}") from exc
        if not reason:
            raise ValueError(f"quote exception #{idx + 1} needs a reason in {path}")
        out[(filename, (parva, adhyaya, verse))] = QuoteException(printed_render, store, reason)
    return out


def quote_exception_applies(
    exceptions: dict[tuple[str, tuple[int, int, int]], QuoteException],
    filename: str | None,
    quote: VerseQuote,
    store: str,
) -> bool:
    if not filename or not exceptions:
        return False
    exc = exceptions.get((Path(filename).name, quote.key))
    return bool(
        exc
        and normalize_verse(quote.text) == exc.printed_render
        and normalize_verse(store) == exc.store
    )


def audit_story_quotes(
    text: str,
    cells: dict[tuple[int, int, int], str],
    *,
    filename: str | None = None,
    exceptions: dict[tuple[str, tuple[int, int, int]], QuoteException] | None = None,
) -> list[tuple[VerseQuote, str]]:
    """Return (quote, expected store cell) mismatches for one story body.

    Quotes whose store cell is absent/empty are skipped (reported as missing
    separately by callers that need the null-census view). Documented
    printed-reading exceptions are preserved only when both the current
    render text and current store text match the recorded manifest entry.
    """
    mismatches: list[tuple[VerseQuote, str]] = []
    for q in parse_story_quotes(text, cells):
        store = (cells.get(q.key) or "").strip()
        if not store:
            continue
        if quote_matches_store(q.text, store):
            continue
        if quote_exception_applies(exceptions or {}, filename, q, store):
            continue
        mismatches.append((q, store))
    return mismatches
