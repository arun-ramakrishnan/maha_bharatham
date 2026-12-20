#!/usr/bin/env python3
"""Backfill OKF story provenance model and structured citations.

Dry-run by default; --apply edits frontmatter in place while preserving every
other byte of the file (notably existing quoted timestamps).  Only the
deterministic subset is filled:

* `generated.model`: the unique explicit `(model ...)` slug in the file's
  Pipeline note; omitted when absent or ambiguous (never guessed).
* `citations`: primary own range + out-of-range blockquote quotes + explicit
  outside-range narrative `claim` refs (see validators/story_citations.py).

Existing `citations` or `generated.model` values are left untouched.  A JSON
coverage report can be written with --report.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

import duckdb

HELPERS = Path(__file__).resolve().parent.parent
ROOT = HELPERS.parent
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import parva_io  # noqa: E402
from validators import frontmatter_schema as fs  # noqa: E402
from validators import story_citations as sc  # noqa: E402

_PIPELINE_RE = re.compile(
    r"^### Pipeline note\s*$(.*?)(?=^#{2,3} |\Z)", re.M | re.S
)
_MODEL_DECL_RE = re.compile(
    r"\(\s*model(?:\s*:\s*|\s+)`?([A-Za-z0-9][A-Za-z0-9._/-]*)`?"
    r"(?=[\s,;:)])",
    re.I,
)


def story_files() -> list[Path]:
    return sorted(
        p
        for p in ROOT.glob("Parvas/*/stories/*.md")
        if p.name != "COVERAGE.md" and p.is_file()
    )


def load_store():
    """Return (keys, cells) from the canonical shlokas conference DB."""
    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        rows = con.execute(
            "SELECT parva, adhyaya, verse, sanskrit FROM shlokas"
        ).fetchall()
    finally:
        con.close()
    cells = {
        (int(p), int(a), int(v)): s
        for p, a, v, s in rows
        if s is not None
    }
    keys = {(int(p), int(a), int(v)) for p, a, v, _s in rows}
    return keys, cells


def extract_model(raw: str) -> tuple[str | None, str]:
    """Return (model_slug, reason).  Unique explicit Pipeline declaration only."""
    body = fs.strip_frontmatter(raw)
    m = _PIPELINE_RE.search(body)
    if not m:
        return None, "no_pipeline_note"
    vals = [v for v in _MODEL_DECL_RE.findall(m.group(1)) if "/" in v or v]
    uniq = sorted(set(vals))
    if not uniq:
        return None, "no_explicit_model"
    if len(uniq) > 1:
        return None, "ambiguous:" + ",".join(uniq)
    return uniq[0], "found"


def _frontmatter_line_span(lines: list[str]) -> tuple[int, int] | None:
    if not lines or lines[0].strip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return 0, i
    return None


def insert_model(raw: str, model: str) -> str:
    """Insert `  model: slug` inside the existing generated block."""
    lines = raw.splitlines(keepends=True)
    span = _frontmatter_line_span(lines)
    if span is None:
        return raw
    _start, close = span
    g = None
    for i in range(1, close):
        if re.match(r"^generated:\s*$", lines[i].rstrip("\r\n")):
            g = i
            break
    if g is None:
        return raw
    last = g
    for i in range(g + 1, close):
        line = lines[i]
        if line.startswith((" ", "\t")):
            last = i
            continue
        if line.strip() == "":
            break
        break
    if not lines[last].endswith(("\n", "\r")):
        lines[last] += "\n"
    lines.insert(last + 1, f"  model: {model}\n")
    return "".join(lines)


def render_citations_block(citations: list[dict]) -> str:
    out = ["citations:\n"]
    for c in citations:
        out.append(f"- parva: {c['parva']}\n")
        out.append(f"  adhyaya: {c['adhyaya']}\n")
        out.append(f"  verse_start: {c['verse_start']}\n")
        out.append(f"  verse_end: {c['verse_end']}\n")
        out.append(f"  kind: {c['kind']}\n")
    return "".join(out)


def insert_citations(raw: str, citations: list[dict]) -> str:
    """Append the block-style citations list before the closing delimiter."""
    lines = raw.splitlines(keepends=True)
    span = _frontmatter_line_span(lines)
    if span is None:
        return raw
    _start, close = span
    if close > 0 and not lines[close - 1].endswith(("\n", "\r")):
        lines[close - 1] += "\n"
    block = render_citations_block(citations).splitlines(keepends=True)
    lines[close:close] = block
    return "".join(lines)


def backfill(
    *,
    apply: bool = False,
    models: bool = True,
    citations: bool = True,
    report_path: Path | None = None,
) -> dict:
    keys, cells = load_store()
    report: dict = {
        "date": dt.date.today().isoformat(),
        "mode": "apply" if apply else "dry_run",
        "files_scanned": 0,
        "models": {
            "backfilled": 0,
            "already_present": 0,
            "unknown": 0,
            "by_model": {},
            "unknown_reasons": {},
            "ambiguous_examples": [],
        },
        "citations": {
            "backfilled": 0,
            "already_present": 0,
            "total_entries": 0,
            "kinds": {},
            "parvas": {},
            "files_with_claims": 0,
            "blockquote_quotes": 0,
            "recension_skipped": 0,
            "in_range_skipped": 0,
            "unresolved_skipped": 0,
        },
    }
    for path in story_files():
        report["files_scanned"] += 1
        raw = path.read_text(encoding="utf-8")
        fm = fs.parse_frontmatter(raw) or {}
        rel = path.relative_to(ROOT).as_posix()
        new = raw

        if models:
            gen = fm.get("generated") if isinstance(fm.get("generated"), dict) else {}
            if gen.get("model"):
                report["models"]["already_present"] += 1
            else:
                slug, reason = extract_model(raw)
                if slug:
                    report["models"]["backfilled"] += 1
                    report["models"]["by_model"][slug] = (
                        report["models"]["by_model"].get(slug, 0) + 1
                    )
                    if apply:
                        new = insert_model(new, slug)
                else:
                    report["models"]["unknown"] += 1
                    report["models"]["unknown_reasons"][reason] = (
                        report["models"]["unknown_reasons"].get(reason, 0) + 1
                    )
                    if reason.startswith("ambiguous:") and len(
                        report["models"]["ambiguous_examples"]
                    ) < 10:
                        report["models"]["ambiguous_examples"].append(rel)

        if citations:
            if "citations" in fm:
                report["citations"]["already_present"] += 1
            else:
                entries, stats = sc.derive_citations(new, path, keys, cells)
                report["citations"]["backfilled"] += 1
                report["citations"]["total_entries"] += len(entries)
                parva = entries[0]["parva"] if entries else "?"
                report["citations"]["parvas"][parva] = (
                    report["citations"]["parvas"].get(parva, 0) + 1
                )
                kinds: dict[str, int] = {}
                for e in entries:
                    kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
                for k, v in kinds.items():
                    report["citations"]["kinds"][k] = (
                        report["citations"]["kinds"].get(k, 0) + v
                    )
                if kinds.get("claim"):
                    report["citations"]["files_with_claims"] += 1
                for key in (
                    "blockquote_quotes",
                    "recension_skipped",
                    "in_range_skipped",
                    "unresolved_skipped",
                ):
                    report["citations"][key] += stats.get(key, 0)
                if apply:
                    new = insert_citations(new, entries)

        if apply and new != raw:
            path.write_text(new, encoding="utf-8")

    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="edit files (else dry-run)")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--models-only", action="store_true")
    group.add_argument("--citations-only", action="store_true")
    ap.add_argument("--report", type=Path, help="write JSON coverage report")
    args = ap.parse_args(argv)
    models = not args.citations_only
    citations = not args.models_only
    report = backfill(
        apply=args.apply,
        models=models,
        citations=citations,
        report_path=args.report,
    )
    print(
        f"{report['mode']}: scanned {report['files_scanned']} files; "
        f"models backfilled={report['models']['backfilled']} "
        f"already={report['models']['already_present']} "
        f"unknown={report['models']['unknown']}; "
        f"citations backfilled={report['citations']['backfilled']} "
        f"already={report['citations']['already_present']} "
        f"entries={report['citations']['total_entries']} "
        f"kinds={report['citations']['kinds']}"
    )
    if args.report:
        print(f"report written: {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
