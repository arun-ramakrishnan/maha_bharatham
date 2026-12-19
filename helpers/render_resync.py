#!/usr/bin/env python3
"""Render blockquote audit + resync (verbatim doctrine).

audit(parva)  -> (exact, drifted, per_file) over every verse blockquote line in
                 the parva, compared to the store sanskrit cell after ॥ न ॥
                 marker trim via the shared helpers/story_quotes.py parser.
main --apply  -> rewrite only drifted verse lines to the store cell verbatim
                 (marker included, per the locked template), preserving
                 speaker lines and apparatus annotations. Default prints report.

Used by the `story` leg of helpers/fresh.py (composite freshness gate v2).
"""
import argparse
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io
import story_quotes


def _cells(parva: int) -> dict:
    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        return {
            (p, a, v): s
            for p, a, v, s in con.execute(
                "SELECT parva, adhyaya, verse, sanskrit FROM shlokas WHERE parva=?",
                [parva],
            ).fetchall()
        }
    finally:
        con.close()


def _story_dir(parva: int) -> Path:
    return (
        parva_io.PARVAS
        / parva_io.PARVA_MAP[parva][0].replace(" ", "_")
        / "stories"
    )


def audit(parva: int):
    """(exact, drifted, drifted_files) over every render file; examples printed."""
    cells = _cells(parva)
    story_dir = _story_dir(parva)
    exceptions = story_quotes.load_story_quote_exceptions(story_dir)
    exact = drift = 0
    drifted_files: dict[str, int] = {}
    examples = []
    for md in sorted(story_dir.glob("*.md")):
        if md.name == "COVERAGE.md":
            continue
        raw = md.read_text(encoding="utf-8", errors="replace")
        mismatches = story_quotes.audit_story_quotes(
            raw, cells, filename=md.name, exceptions=exceptions
        )
        drift += len(mismatches)
        if mismatches:
            drifted_files[md.name] = len(mismatches)
            for q, store in mismatches[: max(0, 10 - len(examples))]:
                examples.append((md.name, q, store))
        for q in story_quotes.parse_story_quotes(raw, cells):
            store = (cells.get(q.key) or "").strip()
            if store and story_quotes.quote_matches_store(q.text, store):
                exact += 1
    for name, q, store in examples:
        print(
            f"--- {name}:{q.line_no + 1} "
            f"{q.parva}.{q.adhyaya}.{q.verse} (heading {q.heading_verse_start})"
        )
        print(f"  render: {story_quotes.normalize_verse(q.text)[:100]}")
        print(f"  store : {story_quotes.normalize_verse(store)[:100]}")
    return exact, drift, drifted_files


def resync(parva: int):
    """Rewrite drifted verse lines to store-verbatim; returns rewrites."""
    cells = _cells(parva)
    story_dir = _story_dir(parva)
    exceptions = story_quotes.load_story_quote_exceptions(story_dir)
    total = 0
    per_file: dict[str, int] = {}
    for md in sorted(story_dir.glob("*.md")):
        if md.name == "COVERAGE.md":
            continue
        text = md.read_text(encoding="utf-8", errors="replace")
        mismatches = story_quotes.audit_story_quotes(
            text, cells, filename=md.name, exceptions=exceptions
        )
        if not mismatches:
            continue
        lines = text.splitlines()
        replacements: dict[int, list[str]] = {}
        for q, _store in mismatches:
            if q.line_no in replacements:
                continue
            store = (cells.get(q.key) or "").strip()
            if not store:
                continue
            speaker = story_quotes.SPEAKER_PREFIX_RE.match(q.text)
            rendered_store = "> " + story_quotes.flatten_verse(store)
            if speaker and q.text[speaker.end():].strip():
                prefix = q.text[: speaker.end()].strip()
                replacements[q.line_no] = ["> " + prefix, "", rendered_store]
            else:
                replacements[q.line_no] = [rendered_store]
        if not replacements:
            continue
        new_lines: list[str] = []
        for idx, line in enumerate(lines):
            new_lines.extend(replacements.get(idx, [line]))
        md.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        per_file[md.name] = len(replacements)
        total += len(replacements)
    return total, per_file


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parva", type=int, default=1)
    ap.add_argument(
        "--apply", action="store_true", help="rewrite drifted verse lines to store-verbatim"
    )
    a = ap.parse_args()
    if a.apply:
        total, per_file = resync(a.parva)
        print(f"rewrote {total} verse blockquote(s) in {len(per_file)} files")
        for name, n in sorted(per_file.items(), key=lambda kv: -kv[1]):
            print(f"  {name}: {n}")
        exact, drift, _ = audit(a.parva)
        print(f"post-apply: exact={exact} drift={drift}")
        return 1 if drift else 0
    exact, drift, files = audit(a.parva)
    print(f"blockquotes exact-match: {exact}, drifted: {drift}")
    print(f"files with drift: {len(files)} of audited")
    for name, n in sorted(files.items(), key=lambda kv: -kv[1]):
        print(f"  {name}: {n}")
    return 1 if drift else 0


if __name__ == "__main__":
    sys.exit(main())
