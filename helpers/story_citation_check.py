#!/usr/bin/env python3
"""Read-only story citation / prose consistency checker (proposal S3).

Checks narrative prose sections of story renders against the shlokas store:

* full ``p.a.v`` / ``p.a.v–w`` citations and parenthetical local verse
  references are checked for existence in ``shlokas.duckdb``;
* citations outside the file's own verse range are flagged unless the
  context explicitly marks them as a cross-reference (or they occur in the
  inherently cross-file What Comes Next / Pipeline / resonance sections);
* quoted Devanagari snippets on a line with a citation must be substrings
  of one of the cited store cells (whitespace, danda and ellipsis tolerant);
* BORI / CE / NK / recension-labelled citations are skipped as edition
  references rather than Vulgate store keys.

The checker never edits files. Exit status is 1 when errors are present
unless ``--warn-only`` is passed. ``--json PATH`` writes a dry-run report.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import re
import sys
from difflib import SequenceMatcher
from dataclasses import asdict, dataclass
from pathlib import Path

import duckdb

HELPERS = Path(__file__).resolve().parent
ROOT = HELPERS.parent
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import parva_io  # noqa: E402
from validators import frontmatter_schema as fs  # noqa: E402

NAME_RE = re.compile(r"^([a-z][a-z0-9]*)_(\d+)_(\d+)_(\d+)-(\d+)\.md$")
HEAD_RE = re.compile(r"^(#{2,4})\s+(.*)$")
FULL_REF_RE = re.compile(
    r"(?<![\d.])(\d{1,2})\.(\d{1,3})\.(\d{1,3})"
    r"(?:\s*[–—-]\s*(?:(\d{1,2})\.(\d{1,3})\.)?(\d{1,3}))?"
    r"(?!\d|\.\d)"
)
PAREN_RE = re.compile(r"\(([^()\n]{1,240})\)")
PLAIN_LOCAL_RE = re.compile(
    r"\b(?:verses?|vv?\.)\s*"
    r"(\d{1,3}(?:\s*[–—-]\s*\d{1,3})?(?:\s*,\s*\d{1,3}(?:\s*[–—-]\s*\d{1,3})?)*)",
    re.I,
)
LOCAL_BODY_RE = re.compile(
    r"^\s*(?:vv?\.\s*)?"
    r"(\d{1,3}(?:\s*(?:[–—-]|,|\band\b|&)\s*\d{1,3})*)"
    r"\s*(?:†|‡|\*)?\s*(?:ff\.?)?\s*$",
    re.I,
)
RECENSION_RE = re.compile(
    r"\b(?:BORI|CE|NK|KM|Vulgate(?:-only)?|critical edition|recension)\b"
)
CROSS_REF_RE = re.compile(
    r"\b(?:next|previous|prior|earlier|later|preceding|following|"
    r"continues?|continued|begins?|began|ends?|ending|starts?|starting|"
    r"closed?|opened?|toward|beyond|after|before|see|cf\.?|compare|"
    r"contrast|echo(?:es|ed)?|parallel(?:s)?|foreshadow(?:s|ed|ing)?|"
    r"forecast|anticipat(?:e|es|ed|ing|ion)|precursor|resonance|allusion|"
    r"returns?|returned|refer(?:s|red|ence)?|cited|cross[- ]?ref(?:erence)?|"
    r"previously|formerly|already|had|will|would|above|below|"
    r"set(?:s)? up|carries|carried|led to|leads to|leaving|passes|"
    r"comes? next|next file|next chapter|earlier chapter|previous chapter|"
    r"as (?:noted|established|introduced|described|narrated|promised|foretold|at)|"
    r"payoff|aftermath|sequel|backstory|back-story|enacted|echoed|echoing|"
    r"into|kept|saved for|vs\.?)\b",
    re.I,
)
DEV_RUN_RE = re.compile(r"[\u0900-\u097F]+(?:\s+[\u0900-\u097F]+)+")
DEV_CHAR_RE = re.compile(r"[\u0900-\u097F]")
QUOTE_RE = re.compile(r'["“]([^"”\n]+)["”]')
DANDA_RE = re.compile(r"[।॥]")
ELLIPSIS_RE = re.compile(r"\.\.\.|…")
TUPLE_REF_RE = re.compile(r"\((\d{1,2}),(\d{1,3}),(\d{1,3})\)")
INLINE_WHAT_NEXT_RE = re.compile(r"^\s*\*\*What comes next\b", re.I)


@dataclass
class Finding:
    file: str
    line: int
    section: str
    kind: str
    severity: str
    citation: str
    message: str
    context: str


@dataclass
class Ref:
    parva: int
    adhyaya: int
    verse_start: int
    verse_end: int
    text: str
    line: int
    start: int
    end: int
    local: bool = False


def _section_kind(heading: str) -> str | None:
    h = heading.strip().lower()
    h = re.sub(r"\s*[-—–].*$", "", h).strip()
    if h.startswith("story analysis"):
        return "analysis"
    if h.startswith("the arc") or h.startswith("arc,"):
        return "arc"
    if h.startswith("character studies") or h == "characters":
        return "character"
    if h.startswith("themes"):
        return "themes"
    if h.startswith("what comes next"):
        return "what_next"
    if h.startswith("pipeline note") or h.startswith("pipeline notes"):
        return "pipeline"
    if "embedding-confirmed resonance" in h or "embedding confirmed resonance" in h:
        return "resonance"
    return None


def _norm_sanskrit(text: str) -> str:
    text = DANDA_RE.sub(" ", text)
    text = re.sub(r"[“”\"'‘’]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _seg_matches(seg: str, st_compact: str) -> bool:
    seg_c = seg.replace(" ", "")
    if not seg_c or seg_c in st_compact:
        return True
    if len(seg_c) <= 2:
        return False
    # Prose quotations often restore sandhi (e.g. visarga before a following
    # consonant) or correct a printed spelling; allow a near-substring match
    # while still flagging quotations that do not substantially occur.
    sm = SequenceMatcher(None, seg_c, st_compact, autojunk=False)
    match = sm.find_longest_match(0, len(seg_c), 0, len(st_compact))
    return (match.size / len(seg_c)) >= 0.8


def _snippet_in_store(snippet: str, store: str) -> bool:
    sn = _norm_sanskrit(snippet)
    st = _norm_sanskrit(store)
    if not sn:
        return True
    st_compact = st.replace(" ", "")
    parts = [p.strip() for p in ELLIPSIS_RE.split(sn) if p.strip()]
    if not parts:
        return True
    if all(_seg_matches(p, st_compact) for p in parts):
        return True
    # An ellipsis can span several cited verses: each fragment may occur in
    # a different store cell, so also test the concatenated cited cells.
    return _seg_sequence_in(parts, st_compact)


def _seg_sequence_in(parts: list[str], hay: str) -> bool:
    pos = 0
    for part in parts:
        pc = part.replace(" ", "")
        idx = hay.find(pc, pos)
        if idx < 0:
            return False
        pos = idx + len(pc)
    return True


def _snippet_in_cells(snippet: str, stores: list[str]) -> bool:
    if any(_snippet_in_store(snippet, sv) for sv in stores):
        return True
    joined = " ".join(stores)
    return bool(stores) and _snippet_in_store(snippet, joined)


def _refs_full(text: str, line_no: int) -> list[Ref]:
    out: list[Ref] = []
    for m in FULL_REF_RE.finditer(text):
        p, a, v1 = map(int, m.group(1, 2, 3))
        if m.group(6):
            p2 = int(m.group(4)) if m.group(4) else p
            a2 = int(m.group(5)) if m.group(5) else a
            v2 = int(m.group(6))
        else:
            p2, a2, v2 = p, a, v1
        out.append(Ref(p, a, v1, v2 if (p2, a2) == (p, a) else v2, m.group(0), line_no, m.start(), m.end()))
    for m in TUPLE_REF_RE.finditer(text):
        p, a, v = map(int, m.groups())
        out.append(Ref(p, a, v, v, f"{p}.{a}.{v}", line_no, m.start(), m.end()))
    return out


def _parse_local_body(body: str, line: str, token_text: str, line_no: int, own_p: int, own_a: int, start: int, end: int) -> list[Ref]:
    out: list[Ref] = []
    if not LOCAL_BODY_RE.match(body):
        return out
    cleaned = re.sub(r"\s*(?:†|‡|\*|ff?\.?)\s*$", "", body.strip(), flags=re.I)
    for part in re.split(r"\s*(?:,|\band\b|&)\s*", cleaned, flags=re.I):
        part = part.strip()
        if not part:
            continue
        rm = re.match(r"^(\d{1,3})\s*[–—-]\s*(\d{1,3})$", part)
        if rm:
            lo, hi = map(int, rm.groups())
        else:
            vm = re.match(r"^(\d{1,3})$", part)
            if not vm:
                continue
            lo = hi = int(vm.group(1))
        if lo > hi:
            lo, hi = hi, lo
        out.append(Ref(own_p, own_a, lo, hi, token_text, line_no, start, end, local=True))
    return out


def _parse_local_parens(line: str, line_no: int, own_p: int, own_a: int) -> list[Ref]:
    out: list[Ref] = []
    seen: set[tuple[int, int, int, int]] = set()
    def add(refs):
        for r in refs:
            key = (r.verse_start, r.verse_end, r.start, r.end)
            if key not in seen:
                seen.add(key)
                out.append(r)
    for m in PAREN_RE.finditer(line):
        body = m.group(1)
        before = line[max(0, m.start() - 18) : m.start()]
        if re.search(r"(?:adhy[aā]ya|chapter)\s*$", before, re.I):
            continue
        # Coordinate tuple (p,a,v) is handled as a full ref; never local.
        if re.match(r"^\s*\d{1,2},\d{1,3},\d{1,3}\s*$", body):
            continue
        if LOCAL_BODY_RE.match(body):
            add(_parse_local_body(body, line, m.group(0), line_no, own_p, own_a, m.start(), m.end()))
            continue
        # Parenthetical combining a Sanskrit quote/gloss with a trailing local
        # citation, e.g. (मधुरम् सान्त्वपूर्वम्, 12) or (उपाद्रवत्, ..., 1).
        if DEV_CHAR_RE.search(body) and "," in body:
            prefix, trail = body.rsplit(",", 1)
            if LOCAL_BODY_RE.match(trail):
                add(_parse_local_body(trail, line, m.group(0), line_no, own_p, own_a, m.start(), m.end()))
                continue
            # allow several trailing refs: phrase, 1, 3-4
            if re.search(r"(?:^|,)\s*\d{1,3}(?:\s*[–—-]\s*\d{1,3})?\s*$", body):
                parts = re.split(r",\s*", body)
                trail_parts = []
                for part in reversed(parts):
                    if LOCAL_BODY_RE.match(part):
                        trail_parts.insert(0, part)
                    else:
                        break
                if trail_parts:
                    add(_parse_local_body(", ".join(trail_parts), line, m.group(0), line_no, own_p, own_a, m.start(), m.end()))
                    continue
        # "verse N: ..." prose label inside a parenthetical
        vm = re.search(r"\bverse[s]?\s+(\d{1,3}(?:\s*[–—-]\s*\d{1,3})?)", body, re.I)
        if vm and DEV_CHAR_RE.search(body):
            add(_parse_local_body(vm.group(1), line, m.group(0), line_no, own_p, own_a, m.start(), m.end()))
    # Unparenthesized prose labels: "verse 12", "Verses 7–12", "vv. 3–5".
    for m in PLAIN_LOCAL_RE.finditer(line):
        before = line[: m.start()]
        if before.count("(") > before.count(")"):
            continue
        add(_parse_local_body(m.group(1), line, m.group(0), line_no, own_p, own_a, m.start(), m.end()))
    return out


def _section_lines(body: str, line_offset: int = 0):
    """Yield (raw_line_no, kind, heading, line) for narrative prose lines."""
    cur_kind: str | None = None
    cur_heading = ""
    for i, line in enumerate(body.splitlines(), 1):
        hm = HEAD_RE.match(line)
        if hm:
            cur_heading = hm.group(2).strip()
            cur_kind = _section_kind(cur_heading)
            continue
        if cur_kind is not None:
            kind = "what_next" if INLINE_WHAT_NEXT_RE.match(line) else cur_kind
            yield i + line_offset, kind, cur_heading, line


def _in_range(ref: Ref, own_p: int, own_a: int, lo: int, hi: int) -> bool:
    return (
        ref.parva == own_p
        and ref.adhyaya == own_a
        and lo <= ref.verse_start
        and ref.verse_end <= hi
    )


def _range_missing(ref: Ref, keys: set[tuple[int, int, int]]) -> list[int]:
    if ref.parva != ref.parva or ref.adhyaya == 0:  # pragma: no cover
        return []
    # Cross-adhyaya ranges are checked at endpoints only; normal ranges all verses.
    missing: list[int] = []
    if ref.verse_end - ref.verse_start > 500:
        return [] if all(
            (ref.parva, ref.adhyaya, v) in keys
            for v in (ref.verse_start, ref.verse_end)
        ) else [ref.verse_start]
    for v in range(ref.verse_start, ref.verse_end + 1):
        if (ref.parva, ref.adhyaya, v) not in keys:
            missing.append(v)
    return missing


def _line_has_cross_ref(line: str, ref: Ref) -> bool:
    return bool(CROSS_REF_RE.search(line) or re.search(r"→|↔|->", line))


def _is_recension(line: str, ref: Ref) -> bool:
    left = line[max(0, ref.start - 30) : ref.start]
    right = line[ref.end : min(len(line), ref.end + 20)]
    return bool(RECENSION_RE.search(left + " " + right))


def check_story(
    path: Path,
    cells: dict[tuple[int, int, int], str],
    keys: set[tuple[int, int, int]],
) -> tuple[list[Finding], dict[str, int]]:
    m = NAME_RE.match(path.name)
    if not m:
        return [], {"skipped_files": 1}
    _up, own_p, own_a, lo, hi = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))
    raw = path.read_text(encoding="utf-8", errors="replace")
    body = fs.strip_frontmatter(raw)
    idx = raw.find(body) if body else -1
    line_offset = raw[:idx].count("\n") if idx >= 0 else 0
    rel = path.relative_to(ROOT).as_posix()
    findings: list[Finding] = []
    stats: dict[str, int] = collections.Counter()
    parva_set = {p for p, _a, _v in keys}
    for line_no, kind, heading, line in _section_lines(body, line_offset):
        if not line.strip():
            continue
        full_refs = _refs_full(line, line_no)
        local_refs = (
            [] if kind in {"pipeline", "resonance"} else _parse_local_parens(line, line_no, own_p, own_a)
        )
        refs = full_refs + local_refs
        for ref in refs:
            stats["citations"] += 1
            if not ref.local and _is_recension(line, ref):
                stats["recension_skipped"] += 1
                continue
            # existence
            missing = _range_missing(ref, keys)
            if missing:
                msg = (
                    f"{ref.text} not found in shlokas.duckdb"
                    + (f" (missing verses: {missing[:8]})" if len(missing) > 1 or ref.verse_end != ref.verse_start else "")
                )
                if ref.parva not in parva_set:
                    sev, k = "warning", "external_parva"
                elif kind in {"what_next", "pipeline", "resonance"} or "pending render" in line.lower():
                    sev, k = "warning", "missing_crossref"
                else:
                    sev, k = "error", "missing_verse"
                findings.append(
                    Finding(rel, line_no, kind, k, sev, ref.text, msg, line.strip()[:220])
                )
            # range (only meaningful when cited parva/adhyaya is this file's)
            if not _in_range(ref, own_p, own_a, lo, hi) and (
                ref.parva == own_p and ref.adhyaya == own_a and ref.local
            ):
                if kind in {"what_next", "pipeline", "resonance"}:
                    stats["outside_allowed_section"] += 1
                elif _line_has_cross_ref(line, ref):
                    stats["cross_ref_marked"] += 1
                else:
                    sev = "error" if kind == "themes" and not ref.local else "warning"
                    k = "outside_range"
                    findings.append(
                        Finding(
                            rel,
                            line_no,
                            kind,
                            k,
                            sev,
                            ref.text,
                            f"{ref.text} outside own range {own_a}.{lo}–{hi} without explicit cross-reference marker",
                            line.strip()[:220],
                        )
                    )
        # Devanagari quoted snippets in prose (not pipeline/resonance)
        if kind not in {"pipeline", "resonance"}:
            snippets: list[tuple[int, str]] = []
            quote_spans = [(qm.start(), qm.end()) for qm in QUOTE_RE.finditer(line)]
            seen_snips: set[tuple[int, str]] = set()
            for qm in QUOTE_RE.finditer(line):
                if DEV_CHAR_RE.search(qm.group(1)):
                    key = (qm.start(), qm.group(1))
                    if key not in seen_snips:
                        seen_snips.add(key)
                        snippets.append(key)
            # Devanagari runs outside double quotes (single-quoted or bare)
            if not line.lstrip().startswith(">"):
                for dm in DEV_RUN_RE.finditer(line):
                    if not any(s <= dm.start() < e for s, e in quote_spans):
                        if len(dm.group(0).split()) >= 2:
                            key = (dm.start(), dm.group(0))
                            if key not in seen_snips:
                                seen_snips.add(key)
                                snippets.append(key)
            # Sentence spans for associating a prose snippet with the
            # citation(s) discussed in the same sentence.
            sent_bounds: list[tuple[int, int]] = []
            start = 0
            for sep in re.finditer(r"(?<=[.!?])\s+", line):
                sent_bounds.append((start, sep.start()))
                start = sep.end()
            sent_bounds.append((start, len(line)))

            for pos, snip in snippets:
                stats["sanskrit_snippets"] += 1
                if not refs:
                    continue
                snip_lo, snip_hi = pos, pos + len(snip)
                span = next(
                    ((a, b) for a, b in sent_bounds if a <= pos < b),
                    (0, len(line)),
                )
                in_sentence = [
                    r for r in refs
                    if span[0] <= r.start <= span[1] or span[0] <= r.end <= span[1]
                ]
                if in_sentence:
                    linked = in_sentence
                else:
                    def _distance(r: Ref) -> int:
                        if r.start <= snip_lo and snip_hi <= r.end:
                            return 0
                        return min(abs(r.start - snip_hi), abs(r.end - snip_lo))

                    best = min(_distance(r) for r in refs)
                    linked = [r for r in refs if _distance(r) == best]
                candidate_keys: list[tuple[int, int, int]] = []
                for r in linked:
                    if r.local and (r.parva != own_p or r.adhyaya != own_a):
                        continue
                    if r.verse_end - r.verse_start > 500:
                        vals = [r.verse_start, r.verse_end]
                    else:
                        vals = list(range(r.verse_start, r.verse_end + 1))
                    candidate_keys.extend((r.parva, r.adhyaya, v) for v in vals)
                stores = [cells[k] for k in candidate_keys if k in cells and cells[k]]
                if stores and not _snippet_in_cells(snip, stores):
                    findings.append(
                        Finding(
                            rel,
                            line_no,
                            kind,
                            "snippet_mismatch",
                            "warning",
                            snip[:80],
                            "Devanagari snippet not found in cited store cell(s) in sentence "
                            + ", ".join(r.text for r in linked),
                            line.strip()[:220],
                        )
                    )
    return findings, stats


def _story_paths(parvas: list[int] | None) -> list[Path]:
    paths: list[Path] = []
    if parvas:
        for p in parvas:
            entry = parva_io.PARVA_MAP.get(p)
            if not entry:
                continue
            d = parva_io.PARVAS / entry[0].replace(" ", "_") / "stories"
            if d.is_dir():
                paths.extend(sorted(x for x in d.glob("*.md") if x.name != "COVERAGE.md"))
    else:
        for d in sorted(parva_io.PARVAS.glob("*/stories")):
            paths.extend(sorted(x for x in d.glob("*.md") if x.name != "COVERAGE.md"))
    return paths


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parva", type=int, action="append", help="restrict to parva number (repeatable; default all story dirs)")
    ap.add_argument("--warn-only", action="store_true", help="always exit 0; report findings only")
    ap.add_argument("--json", metavar="PATH", help="write JSON dry-run report")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        rows = con.execute(
            "SELECT parva, adhyaya, verse, verse_end, sanskrit FROM shlokas"
        ).fetchall()
    finally:
        con.close()
    keys: set[tuple[int, int, int]] = set()
    cells: dict[tuple[int, int, int], str] = {}
    for p, a, v, ve, s in rows:
        for vv in range(v, (ve or v) + 1):
            keys.add((p, a, vv))
        cells[(p, a, v)] = s or ""
    paths = _story_paths(args.parva)
    all_findings: list[Finding] = []
    totals: collections.Counter = collections.Counter()
    per_file: dict[str, list[Finding]] = {}
    for path in paths:
        fs_findings, stats = check_story(path, cells, keys)
        totals.update(stats)
        if fs_findings:
            per_file[path.relative_to(ROOT).as_posix()] = fs_findings
            all_findings.extend(fs_findings)
        totals["files"] += 1
    errors = [f for f in all_findings if f.severity == "error"]
    warnings = [f for f in all_findings if f.severity == "warning"]
    by_kind = collections.Counter((f.kind, f.severity) for f in all_findings)
    if not args.quiet:
        print(
            f"story citation check: {totals['files']} files, {totals['citations']} citations "
            f"({totals['recension_skipped']} recension skipped), "
            f"{len(errors)} error(s), {len(warnings)} warning(s)"
        )
        print(
            "  types: "
            + (", ".join(f"{k}={v}" for (k, _s), v in sorted(by_kind.items())) or "none")
        )
        for kind, sev in [("missing_verse", "error"), ("outside_range", "error"), ("missing_crossref", "warning"), ("snippet_mismatch", "warning"), ("external_parva", "warning"), ("outside_range", "warning")]:
            matches = [f for f in all_findings if f.kind == kind and f.severity == sev]
            if matches:
                print(f"\n{sev.upper()} {kind}: {len(matches)}")
                for f in matches[:20]:
                    print(f"  {f.file}:{f.line} [{f.section}] {f.citation} — {f.message}")
                if len(matches) > 20:
                    print(f"  ... and {len(matches) - 20} more")
    if args.json:
        out = {
            "date": dt.date.today().isoformat(),
            "tool": "helpers/story_citation_check.py",
            "what": "read-only story citation/prose consistency dry-run (proposal S3)",
            "scope": {"parvas": args.parva, "files": totals["files"]},
            "summary": {
                **totals,
                "errors": len(errors),
                "warnings": len(warnings),
                "by_kind": {f"{k}:{s}": n for (k, s), n in by_kind.items()},
                "files_with_findings": len(per_file),
            },
            "findings": [asdict(f) for f in all_findings],
        }
        out_path = Path(args.json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        if not args.quiet:
            print(f"\nwrote {args.json}")
    return 0 if args.warn_only or not errors else 1


if __name__ == "__main__":
    sys.exit(main())
