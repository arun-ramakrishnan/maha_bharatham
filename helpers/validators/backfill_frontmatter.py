#!/usr/bin/env python3
"""Idempotent story-frontmatter backfill (validation layer S1).

Stamps OKF frontmatter onto story files that have none, deriving fields from
the filename (parva/upaparva/adhyaya/verse_start/verse_end). Header contract:

  generated.by  terse producer id ("render_extract.py/v1")
  generated.at  the file's git first-add author time, UTC ISO-8601 with a
                'Z' suffix (creation time of the note)
  sources[0]    the story markdown itself: id "story", repo-relative path
                under Parvas/<Parva>/stories/, title = filename

`sources[]` never references scratch or store .txt artifacts. Files that
already carry frontmatter are skipped unless --fix-resources normalizes
their source block or --normalize-generated rewrites the generated block.

Usage:
  backfill_frontmatter.py                       # dry-run report
  backfill_frontmatter.py --apply               # stamp missing frontmatter
  backfill_frontmatter.py --apply --skip F [F…] # stamp except named files
  backfill_frontmatter.py --fix-resources       # rewrite existing sources[]
  backfill_frontmatter.py --normalize-generated # terse by + git create time UTC
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
HELPERS = HERE.parent
ROOT = HELPERS.parent
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import parva_io  # noqa: E402
import validators.frontmatter_schema as fs  # noqa: E402

NAME_RE = re.compile(r"^([a-z][a-z0-9]*)_(\d+)_(\d+)_(\d+)-(\d+)\.md$")
SOURCE_BLOCK_RE = re.compile(
    r"(?ms)^sources:\n- id: [^\n]+\n  resource: [^\n]+\n  title: [^\n]+\n"
)
GENERATED_RE = re.compile(
    r"(?ms)(^generated:\n  by: )[^\n]+(\n  at: )[^\n]+"
)
GENERATED_BY = "render_extract.py/v1"


class _Dumper(yaml.SafeDumper):
    pass


def _str_presenter(dumper, data):
    if "\n" in data or data.startswith((" ", "-", "?", ":", "[", "]", "{", "}", "#")):
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="'")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


_Dumper.add_representer(str, _str_presenter)


def _story_files() -> list[Path]:
    return sorted(
        p
        for p in ROOT.glob("Parvas/*/stories/*.md")
        if p.name != "COVERAGE.md" and p.is_file()
    )


def _derived_fields(path: Path, text: str) -> dict:
    m = NAME_RE.match(path.name)
    if not m:
        raise ValueError(f"unexpected story filename: {path.name}")
    up, pno_s, adh_s, lo_s, hi_s = m.groups()
    pno, adh, lo, hi = int(pno_s), int(adh_s), int(lo_s), int(hi_s)
    short, _pdir, _db = parva_io.parva_info(pno)

    at = _git_created_utc(path)
    if at is None:
        raise SystemExit(f"cannot determine git creation time for {path.relative_to(ROOT)}")
    by = GENERATED_BY
    rel = path.relative_to(ROOT).as_posix()
    source = {
        "id": "story",
        "resource": rel,
        "title": path.name,
    }

    return {
        "type": "story",
        "parva": short,
        "upaparva": up,
        "adhyaya": adh,
        "verse_start": lo,
        "verse_end": hi,
        "status": "stable",
        "generated": {"by": by, "at": at},
        "sources": [source],
    }


def _render_frontmatter(data: dict) -> str:
    body = yaml.dump(
        data,
        Dumper=_Dumper,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=1000,
    )
    return f"---\n{body}---\n\n"


def _git_created_utc(path: Path) -> str | None:
    """First-add author timestamp for the story file, as UTC ISO-8601 'Z'."""
    rel = path.relative_to(ROOT).as_posix()
    try:
        proc = subprocess.run(
            [
                "git",
                "log",
                "--diff-filter=A",
                "--follow",
                "--format=%aI",
                "--",
                rel,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    stamps = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if not stamps:
        return None
    try:
        created = dt.datetime.fromisoformat(stamps[-1])
    except ValueError:
        return None
    if created.tzinfo is None:
        created = created.replace(tzinfo=dt.timezone.utc)
    return created.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument(
        "--fix-resources",
        action="store_true",
        help="normalize existing frontmatter sources[] to the story file path",
    )
    ap.add_argument(
        "--normalize-generated",
        action="store_true",
        help="set generated.by=render_extract.py/v1 and generated.at to the "
        "story file's git first-add creation time in UTC",
    )
    ap.add_argument("--skip", nargs="*", default=[], help="story filenames to leave untouched")
    args = ap.parse_args()
    skip = set(args.skip)
    missing: list[Path] = []
    present = 0
    fixed_resources = 0
    normalized = 0
    for p in _story_files():
        if p.name in skip:
            continue
        text = p.read_text(encoding="utf-8")
        if fs.parse_frontmatter(text) is not None:
            present += 1
            if args.fix_resources:
                rel = p.relative_to(ROOT).as_posix()
                new = SOURCE_BLOCK_RE.sub(
                    (
                        "sources:\n"
                        "- id: story\n"
                        f"  resource: {rel}\n"
                        f"  title: {p.name}\n"
                    ),
                    text,
                )
                if new != text:
                    p.write_text(new, encoding="utf-8")
                    fixed_resources += 1
                text = p.read_text(encoding="utf-8")
            if args.normalize_generated:
                created = _git_created_utc(p)
                if created is None:
                    raise SystemExit(
                        f"cannot determine git creation time for {p.relative_to(ROOT)}"
                    )
                new = GENERATED_RE.sub(
                    lambda m: f"{m.group(1)}{GENERATED_BY}{m.group(2)}{created}",
                    text,
                )
                if new != text:
                    p.write_text(new, encoding="utf-8")
                    normalized += 1
            continue
        missing.append(p)
        if args.apply:
            data = _derived_fields(p, text)
            p.write_text(_render_frontmatter(data) + text, encoding="utf-8")
    verb = "stamped" if args.apply else "missing"
    print(f"story files: total={len(_story_files())} present={present} {verb}={len(missing)}")
    if args.fix_resources:
        print(f"source blocks normalized to story paths: {fixed_resources}")
    if args.normalize_generated:
        print(f"generated blocks normalized: {normalized}")
    if missing:
        print("first missing:", ", ".join(p.name for p in missing[:5]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
