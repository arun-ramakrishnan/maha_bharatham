#!/usr/bin/env python3
"""Structured story citations: derivation, schema/semantic validation, edges.

Story frontmatter may carry an optional `citations` list (doc/okf/story.v1.json
for the schema).  This module owns the non-schema rules and the deterministic
backfill derivation:

* `primary` is the file's own rendered verse range;
* `quoted` is an explicit out-of-range blockquote verse (the primary
  blockquotes are already represented by `primary`, so backfill does not emit
  duplicate entries for them);
* `claim` is an explicit full `p.a.v` / `p.a.v–w` reference in narrative prose
  (Story Analysis, arc/character/themes, What Comes Next, resonance and
  Recension notes), excluding recension-labelled refs and the file's own range.

Backfill never guesses: unresolved references and recension-labelled
citations are skipped and counted in the coverage report.  The semantic
validator resolves every non-`external` citation to `shlokas.duckdb` cells.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

HELPERS = Path(__file__).resolve().parent.parent
ROOT = HELPERS.parent
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import parva_io  # noqa: E402
import story_citation_check as scc  # noqa: E402
import story_quotes  # noqa: E402
from validators import frontmatter_schema as fs  # noqa: E402
from validators.ontology import CITATION_KINDS, classify_section_kind  # noqa: E402

SHORT_TO_PARVA = {
    short: pno for pno, (_name, short) in parva_io.PARVA_REGISTRY.items()
}
PARVA_TO_SHORT = {
    pno: short for pno, (_name, short) in parva_io.PARVA_REGISTRY.items()
}

_HEAD_RE = re.compile(r"^(#{2,4})\s+(.*)$")
_CLAIM_HEAD_RE = re.compile(
    r"^(?:story analysis|the arc|arc,|character studies|characters|themes|"
    r"what comes next|recension|structural resonances|embedding[- ]confirmed resonances)",
    re.I,
)


@dataclass(frozen=True)
class Tokenized:
    path: Path
    parva_no: int
    parva: str
    adhyaya: int
    verse_start: int
    verse_end: int


def story_target(path: Path) -> Tokenized | None:
    """Parse the filename's parva/adhyaya/verse range (None if non-story)."""
    m = scc.NAME_RE.match(path.name)
    if not m:
        return None
    _up, pno, adh, lo, hi = m.groups()
    pno_i, adh_i, lo_i, hi_i = int(pno), int(adh), int(lo), int(hi)
    short = PARVA_TO_SHORT.get(pno_i)
    if short is None:
        return None
    return Tokenized(path, pno_i, short, adh_i, lo_i, hi_i)


def _in_own_range(p: int, a: int, lo: int, hi: int, t: Tokenized) -> bool:
    return p == t.parva_no and a == t.adhyaya and t.verse_start <= lo and hi <= t.verse_end


def _all_present(keys: set[tuple[int, int, int]], p: int, a: int, lo: int, hi: int) -> bool:
    if lo > hi or hi - lo > 1000:
        return False
    return all((p, a, v) in keys for v in range(lo, hi + 1))


def _claim_section(level: int, heading: str) -> str | None:
    h = heading.strip()
    low = h.lower()
    if low.startswith("pipeline"):
        return None
    if low.startswith("recension"):
        return "recension"
    if _CLAIM_HEAD_RE.match(h):
        return "narrative"
    if level == 2:
        # a new H2 outside narrative sections closes recension/claim context
        return None
    return None


def derive_citations(
    raw: str,
    path: Path,
    keys: set[tuple[int, int, int]],
    cells: dict[tuple[int, int, int], str] | None = None,
) -> tuple[list[dict], dict[str, int]]:
    """Derive the deterministic citations list for one story file.

    Returns (citations, stats).  Existing frontmatter is ignored; callers use
    this only for backfill/validation audits.
    """
    t = story_target(path)
    stats: dict[str, int] = {
        "primary": 0,
        "quoted": 0,
        "claim": 0,
        "blockquote_quotes": 0,
        "recension_skipped": 0,
        "in_range_skipped": 0,
        "unresolved_skipped": 0,
    }
    if t is None:
        return [], stats
    body = fs.strip_frontmatter(raw)
    primary = {
        "parva": t.parva,
        "adhyaya": t.adhyaya,
        "verse_start": t.verse_start,
        "verse_end": t.verse_end,
        "kind": "primary",
    }
    cited: set[tuple[str, int, int, int, int]] = {
        (t.parva, t.adhyaya, t.verse_start, t.verse_end, 0)
    }
    quoted: list[tuple[int, int, int, str]] = []
    quotes = story_quotes.parse_story_quotes(body, cells)
    stats["blockquote_quotes"] = len(quotes)
    for q in quotes:
        if _in_own_range(q.parva, q.adhyaya, q.verse, q.verse, t):
            continue
        short = PARVA_TO_SHORT.get(q.parva)
        if short is None or not _all_present(keys, q.parva, q.adhyaya, q.verse, q.verse):
            stats["unresolved_skipped"] += 1
            continue
        key = (short, q.adhyaya, q.verse, q.verse, 1)
        if key not in cited:
            cited.add(key)
            quoted.append((q.parva, q.adhyaya, q.verse, short))

    claims: dict[tuple[int, int, int, int], str] = {}
    cur_claim: str | None = None
    in_claim = False
    for line in body.splitlines():
        hm = _HEAD_RE.match(line)
        if hm:
            level = len(hm.group(1))
            heading = hm.group(2).strip()
            if level == 2:
                kind = classify_section_kind(heading)
                if heading.strip().lower().startswith(("pipeline", "recension")):
                    in_claim = heading.strip().lower().startswith("recension")
                    cur_claim = "recension" if in_claim else None
                elif kind in {"story_analysis", "resonance"}:
                    in_claim = True
                    cur_claim = "narrative"
                elif heading.strip().lower().startswith("what comes next"):
                    in_claim = True
                    cur_claim = "narrative"
                else:
                    in_claim = False
                    cur_claim = None
            elif level == 3 and heading.strip().lower().startswith("recension"):
                in_claim = True
                cur_claim = "recension"
            elif level == 3 and heading.strip().lower().startswith("pipeline"):
                in_claim = False
                cur_claim = None
            continue
        if not in_claim or not line.strip() or line.lstrip().startswith(">"):
            continue
        for ref in scc._refs_full(line, 0):
            if ref.parva not in PARVA_TO_SHORT:
                stats["unresolved_skipped"] += 1
                continue
            if scc._is_recension(line, ref):
                stats["recension_skipped"] += 1
                continue
            if _in_own_range(ref.parva, ref.adhyaya, ref.verse_start, ref.verse_end, t):
                stats["in_range_skipped"] += 1
                continue
            if not _all_present(keys, ref.parva, ref.adhyaya, ref.verse_start, ref.verse_end):
                stats["unresolved_skipped"] += 1
                continue
            claims[(ref.parva, ref.adhyaya, ref.verse_start, ref.verse_end)] = (
                PARVA_TO_SHORT[ref.parva]
            )

    out = [primary]
    stats["primary"] = 1
    for _p, adh, v, short in sorted(quoted, key=lambda x: (x[0], x[1], x[2])):
        out.append(
            {
                "parva": short,
                "adhyaya": adh,
                "verse_start": v,
                "verse_end": v,
                "kind": "quoted",
            }
        )
        stats["quoted"] += 1
    for (pno, adh, lo, hi), short in sorted(claims.items()):
        out.append(
            {
                "parva": short,
                "adhyaya": adh,
                "verse_start": lo,
                "verse_end": hi,
                "kind": "claim",
            }
        )
        stats["claim"] += 1
    return out, stats


def validate_citations(
    data: dict,
    path: Path | None,
    keys: set[tuple[int, int, int]],
) -> list[str]:
    """Semantic validation for `citations` (schema validation is separate)."""
    citations = data.get("citations")
    if citations is None:
        return []
    if not isinstance(citations, list):
        return ["citations: must be a list"]
    t = story_target(path) if path is not None else None
    out: list[str] = []
    primaries = 0
    for idx, c in enumerate(citations):
        loc = f"citations[{idx}]"
        if not isinstance(c, dict):
            out.append(f"{loc}: must be an object")
            continue
        parva = c.get("parva")
        adh = c.get("adhyaya")
        lo = c.get("verse_start")
        hi = c.get("verse_end")
        kind = c.get("kind")
        if kind not in CITATION_KINDS:
            out.append(f"{loc}.kind: invalid citation kind {kind!r}")
            continue
        if not (isinstance(adh, int) and isinstance(lo, int) and isinstance(hi, int)):
            out.append(f"{loc}: adhyaya/verse_start/verse_end must be integers")
            continue
        if adh < 1 or lo < 1 or hi < 1:
            out.append(f"{loc}: adhyaya/verse_start/verse_end must be >= 1")
            continue
        if hi < lo:
            out.append(f"{loc}.verse_end: must be >= verse_start ({hi} < {lo})")
            continue
        if parva not in SHORT_TO_PARVA:
            out.append(f"{loc}.parva: unknown parva {parva!r}")
            continue
        external = c.get("external") is True
        if kind == "primary":
            primaries += 1
            if external:
                out.append(f"{loc}: primary citation cannot be external")
            if t is not None and not (
                parva == t.parva
                and adh == t.adhyaya
                and lo == t.verse_start
                and hi == t.verse_end
            ):
                out.append(
                    f"{loc}: primary citation {parva} {adh}.{lo}-{hi} does not "
                    f"match file range {t.parva} {t.adhyaya}.{t.verse_start}-{t.verse_end}"
                )
        if external:
            continue
        pno = SHORT_TO_PARVA[parva]
        if not _all_present(keys, pno, adh, lo, hi):
            missing = [
                v
                for v in range(lo, min(hi, lo + 500) + 1)
                if (pno, adh, v) not in keys
            ]
            detail = ",".join(str(v) for v in missing[:3]) or "range too long"
            out.append(
                f"{loc}: citation {parva} {adh}.{lo}-{hi} does not resolve in "
                f"shlokas.duckdb (missing vv. {detail})"
            )
    if primaries > 1:
        out.append(f"citations: {primaries} primary entries; expected at most one")
    return out


def derive_citation_edges(
    raw: str,
    rel: str,
    path: Path | None = None,
    cells: dict[tuple[int, int, int], str] | None = None,
) -> list[tuple]:
    """Derive S6 story_citations table rows for one story file.

    Rows: (story_file, section_kind, parva, adhyaya, verse_start, verse_end,
    relation).  Frontmatter citations have section_kind NULL (file-level);
    blockquote rows carry the enclosing H2's controlled section kind.
    Identical rows are collapsed; output is sorted deterministically.
    """
    rows: set[tuple] = set()
    fm = fs.parse_frontmatter(raw) or {}
    citations = fm.get("citations")
    if isinstance(citations, list):
        for c in citations:
            if not isinstance(c, dict):
                continue
            short = c.get("parva")
            pno = SHORT_TO_PARVA.get(short)
            adh, lo, hi = c.get("adhyaya"), c.get("verse_start"), c.get("verse_end")
            kind = c.get("kind")
            if (
                pno is None
                or not isinstance(adh, int)
                or not isinstance(lo, int)
                or not isinstance(hi, int)
                or kind not in CITATION_KINDS
            ):
                continue
            rows.add((rel, None, pno, adh, lo, hi, kind))

    body = fs.strip_frontmatter(raw)
    headings: list[str] = []
    cur = ""
    for line in body.splitlines():
        if line.startswith("## "):
            cur = line[3:].strip()
        headings.append(cur)
    for q in story_quotes.parse_story_quotes(body, cells):
        heading = headings[q.line_no] if q.line_no < len(headings) else ""
        rows.add(
            (
                rel,
                classify_section_kind(heading),
                q.parva,
                q.adhyaya,
                q.verse,
                q.verse,
                "quoted",
            )
        )
    return sorted(rows, key=lambda r: (r[0], r[1] or "", r[2], r[3], r[4], r[5], r[6]))
