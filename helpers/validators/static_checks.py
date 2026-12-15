#!/usr/bin/env python3
"""Fast static checks for sanathanam story renders (validation layer S2 v1).

Checks (proposal validation_layer_2026_12_14 §2.2, checks 1–4):
  1. frontmatter contract — story files parse YAML frontmatter, pass
     doc/okf/story.v1.json, and agree with the filename stem.
  2. COVERAGE ↔ files sync — done rows (✅) point at existing files that
     pass story_check; pending rows (⏳/⚠️) have no file yet; every story
     file has a COVERAGE row in its parva's COVERAGE.md.
  3. chain-link integrity — every relative link on a > **Chain:** line
     resolves to an existing file.
  4. heading discipline — H1 names the filename range; per-verse headings
     use the filename parva/adhyaya/range and matching [Parvan]; H3
     Recension/Pipeline notes are present; no H2 repeats within a file; a
     Sanskrit speaker line is never an H2.

Checks 5 (verbatim spot-audit) and 6 (reserved-file rules) are deferred
until the first gate run, per the proposal.

Usage:
  static_checks.py [--dirty | --full] [--check]
  --dirty is the default (git porcelain scope of dirty story files);
  --full checks the whole corpus; git failure degrades to full.
"""
from __future__ import annotations

import argparse
from collections import Counter
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
HELPERS = HERE.parent
ROOT = HELPERS.parent
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import parva_io  # noqa: E402
import story_check  # noqa: E402
import validators.frontmatter_schema as fs  # noqa: E402
from validators.normalize_headings import SPEAKER_H2_RE  # noqa: E402

NAME_RE = re.compile(
    r"^([a-z][a-z0-9]*)_(\d+)_(\d+)_(\d+)-(\d+)\.md$"
)
COVERAGE_ROW_RE = re.compile(
    r"^\|\s*([0-9.]+[–-][0-9.]+)\s*\|\s*([✅⏳⚠️])\s*\|\s*(\S+\.md)\s*\|$"
)
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
VERSE_HEAD_RE = re.compile(
    r"^(#{2,3}) (\d+)\.(\d+)\.(\d+)(?:[–-](\d+))?(?:\s+(.*)|$)", re.M
)
BRACKET_RE = re.compile(r"\[([^\]]+)\]\s*(?:†.*|\([^)]*\)\s*)*$")

_SCOPE: set[Path] | None = None


# --------------------------------------------------------------------------- #
# scope helpers                                                               #
# --------------------------------------------------------------------------- #
def _dirty_files() -> set[Path] | None:
    """Dirty/untracked paths from git porcelain, or None when git fails."""
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain=v1", "--untracked-files=all"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    paths: set[Path] = set()
    for line in out.stdout.splitlines():
        if len(line) < 4:
            continue
        raw = line[3:].strip()
        if " -> " in raw:
            raw = raw.rsplit(" -> ", 1)[1]
        if raw.startswith('"') and raw.endswith('"'):
            raw = raw[1:-1]
        paths.add((ROOT / raw).resolve())
    return paths


def _dirty_story_scope() -> set[Path] | None:
    rels = _dirty_files()
    if rels is None:
        return None
    out: set[Path] = set()
    for p in rels:
        try:
            rel = p.relative_to(ROOT)
        except ValueError:
            continue
        parts = rel.parts
        if (
            len(parts) == 4
            and parts[0] == "Parvas"
            and parts[2] == "stories"
            and p.suffix == ".md"
            and p.name != "COVERAGE.md"
        ):
            out.add(p)
    return out


def _story_files(scope: set[Path] | None) -> list[Path]:
    if scope is not None:
        return sorted(
            p for p in scope
            if p.is_file() and p.suffix == ".md" and p.name != "COVERAGE.md"
        )
    return sorted(
        p for p in ROOT.glob("Parvas/*/stories/*.md")
        if p.name != "COVERAGE.md"
    )


def _rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def _filename_parts(name: str):
    m = NAME_RE.match(name)
    if not m:
        return None
    up, pno, adh, lo, hi = m.groups()
    return up, int(pno), int(adh), int(lo), int(hi)


def _expected_parva(pno: int) -> str | None:
    entry = parva_io.PARVA_MAP.get(pno)
    return entry[1] if entry else None


# --------------------------------------------------------------------------- #
# 1. frontmatter contract                                                     #
# --------------------------------------------------------------------------- #
def check_frontmatter_contract(scope: set[Path] | None = None) -> list[str]:
    if scope is None:
        scope = _SCOPE
    failures: list[str] = []
    for p in _story_files(scope):
        rel = _rel(p)
        parts = _filename_parts(p.name)
        if parts is None:
            failures.append(
                f"{rel}: filename is not <upaparva>_<parva>_<adhyaya>_<start>-<end>.md"
            )
        text = p.read_text(encoding="utf-8", errors="replace")
        fm = fs.parse_frontmatter(text)
        if fm is None:
            failures.append(f"{rel}: missing or malformed frontmatter")
            continue
        for err in fs.validate_frontmatter(fm):
            failures.append(f"{rel}: frontmatter {err}")
        if parts is None:
            continue
        up, pno, adh, lo, hi = parts
        short = _expected_parva(pno)
        if short is None:
            failures.append(f"{rel}: parva {pno} not registered in PARVA_MAP")
        else:
            expected = {
                "parva": short,
                "upaparva": up,
                "adhyaya": adh,
                "verse_start": lo,
                "verse_end": hi,
            }
            for key, want in expected.items():
                if key in fm and fm[key] != want:
                    failures.append(
                        f"{rel}: frontmatter {key}={fm[key]!r} != filename {want!r}"
                    )
            sources = fm.get("sources")
            if (
                not isinstance(sources, list)
                or not sources
                or not isinstance(sources[0], dict)
                or sources[0].get("id") != "story"
                or sources[0].get("resource") != rel
            ):
                failures.append(
                    f"{rel}: frontmatter sources[0] must be "
                    f"{{id: story, resource: {rel}}}"
                )
    return failures


# --------------------------------------------------------------------------- #
# 2. COVERAGE ↔ files sync                                                    #
# --------------------------------------------------------------------------- #
def check_coverage_sync() -> list[str]:
    failures: list[str] = []
    stories_dirs = sorted(p for p in ROOT.glob("Parvas/*/stories") if p.is_dir())
    for sdir in stories_dirs:
        cov = sdir / "COVERAGE.md"
        cov_rel = _rel(cov) if cov.exists() else _rel(sdir / "COVERAGE.md")
        disk = {
            p.name for p in sdir.glob("*.md") if p.name != "COVERAGE.md"
        }
        if not cov.exists():
            if disk:
                failures.append(f"{cov_rel}: missing COVERAGE.md for {len(disk)} story file(s)")
            continue
        rows: list[tuple[int, str, str, str]] = []
        for lineno, line in enumerate(
            cov.read_text(encoding="utf-8", errors="replace").splitlines(), 1
        ):
            m = COVERAGE_ROW_RE.match(line)
            if m:
                rng, status, fname = m.groups()
                rows.append((lineno, rng, status, fname))
        row_files = {r[3] for r in rows}
        for lineno, _rng, status, fname in rows:
            path = sdir / fname
            if status == "✅":
                if not path.exists():
                    failures.append(
                        f"{cov_rel}:{lineno}: ✅ row points at missing file {fname}"
                    )
                    continue
                missing, deficit, _nv = story_check.check_file(path)
                if missing or deficit:
                    detail = f"missing={missing}"
                    if deficit:
                        detail += f" fields={deficit}"
                    failures.append(
                        f"{cov_rel}:{lineno}: ✅ {fname} fails story_check ({detail})"
                    )
            elif path.exists():
                failures.append(
                    f"{cov_rel}:{lineno}: {status} row has existing file {fname} "
                    "(COVERAGE flip requires story_check pass)"
                )
        for fname in sorted(disk - row_files):
            failures.append(f"{_rel(sdir / fname)}: story file has no COVERAGE row in {cov_rel}")
    return failures


# --------------------------------------------------------------------------- #
# 3. chain-link integrity                                                     #
# --------------------------------------------------------------------------- #
def check_chain_links(scope: set[Path] | None = None) -> list[str]:
    if scope is None:
        scope = _SCOPE
    failures: list[str] = []
    for p in _story_files(scope):
        rel = _rel(p)
        text = fs.strip_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        lines = text.splitlines()
        chain_line = next((ln for ln in lines[:8] if "**Chain:**" in ln), None)
        if chain_line is None:
            failures.append(f"{rel}: missing > **Chain:** line near top")
            continue
        for target in LINK_RE.findall(chain_line):
            target = target.strip()
            if not target or target.startswith(("#", "http://", "https://", "mailto:")):
                continue
            target = target.split()[0].strip("<>")
            dest = (p.parent / urllib.parse.unquote(target)).resolve()
            if not dest.exists():
                failures.append(f"{rel}: Chain link target missing: {target}")
    return failures


# --------------------------------------------------------------------------- #
# 4. heading discipline                                                       #
# --------------------------------------------------------------------------- #
def _h1_parvan(h1: str) -> str | None:
    # Variant H1: "# 1.1.261–280 — Anukramaṇikāparva: ..." (parvan before
    # colon) vs "# 1.14.1–7 — The wedding of Jaratkāru: ..." (episode title
    # before colon, parvan in trailing brackets). Only accept a parvan-shaped
    # candidate here; otherwise skip the bracket comparison below.
    m = re.match(r"^# \d+\.\d+\.\d+[–-]\d+\s+—\s+([^:]+):", h1)
    if m:
        cand = m.group(1).strip()
        if cand.lower().endswith("parva") or cand == "Khāṇḍavadāha":
            return cand
        return None
    # New style "# Saṃbhavaparva 1.145.1–20 ..." and old style
    # "# Āstīkaparva Opens — 1.13.1–20 ...": the parvan is the first token.
    # Some legacy H1s start with the episode title instead ("# The Dialogue
    # in the Pit — 1.13.21–36 ...") and carry no parvan name; return None so
    # the [Parvan] bracket comparison is skipped for those.
    m = re.match(r"^# (\S+)\b", h1)
    if m and not re.match(r"^\d+\.\d+\.\d+", m.group(1)):
        token = m.group(1)
        if token.lower().endswith("parva") or token == "Khāṇḍavadāha":
            return token
    return None


def check_heading_discipline(scope: set[Path] | None = None) -> list[str]:
    if scope is None:
        scope = _SCOPE
    failures: list[str] = []
    for p in _story_files(scope):
        rel = _rel(p)
        parts = _filename_parts(p.name)
        if parts is None:
            continue  # already reported by check 1
        _up, pno, adh, lo, hi = parts
        text = fs.strip_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        lines = text.splitlines()
        h1 = lines[0] if lines else ""
        if not h1.startswith("# "):
            failures.append(f"{rel}: missing H1 title")
        else:
            hm = re.search(r"(\d+)\.(\d+)\.(\d+)(?:[–-](\d+))?", h1)
            if not hm:
                failures.append(f"{rel}: H1 has no verse range")
            else:
                a, b, c, d = hm.groups()
                ok = (
                    int(a) == pno
                    and int(b) == adh
                    and int(c) == lo
                    and (
                        (d is not None and int(d) == hi)
                        or (d is None and lo == hi)
                    )
                )
                if not ok:
                    failures.append(
                        f"{rel}: H1 range {hm.group(0)} != filename "
                        f"{pno}.{adh}.{lo}-{hi}"
                    )
        h1_parva = _h1_parvan(h1) if h1.startswith("# ") else None
        verse_heads = VERSE_HEAD_RE.findall(text)
        if not verse_heads:
            failures.append(f"{rel}: no per-verse headings")
        for _level, a, b, c, d, rest in verse_heads:
            if int(a) != pno or int(b) != adh:
                failures.append(
                    f"{rel}: verse heading {a}.{b}.{c} != filename parva/adhyaya "
                    f"{pno}.{adh}"
                )
            if int(c) < lo or int(c) > hi or (d and int(d) > hi):
                failures.append(
                    f"{rel}: verse heading {a}.{b}.{c}"
                    + (f"–{d}" if d else "")
                    + f" outside filename range {lo}–{hi}"
                )
            if rest:
                bm = BRACKET_RE.search(rest.rstrip())
                if bm and h1_parva and bm.group(1) != h1_parva:
                    failures.append(
                        f"{rel}: verse heading parvan [{bm.group(1)}] != H1 parvan "
                        f"{h1_parva}"
                    )
        if not re.search(r"^###\s+Recension\s+note\b", text, re.I | re.M):
            failures.append(f"{rel}: missing ### Recension Note heading")
        if not re.search(r"^###\s+Pipeline\s+note\b", text, re.I | re.M):
            failures.append(f"{rel}: missing ### Pipeline Note heading")
        for sp in SPEAKER_H2_RE.findall(text):
            failures.append(
                f"{rel}: speaker line is an H2 heading — {sp!r} "
                "(run normalize_headings.py --apply)"
            )
        repeated = Counter(ln[3:].strip() for ln in lines if ln.startswith("## "))
        for h, n in sorted((h, n) for h, n in repeated.items() if n > 1):
            failures.append(f"{rel}: H2 heading repeated {n}x — {h[:60]!r}")
    return failures


# --------------------------------------------------------------------------- #
# driver                                                                      #
# --------------------------------------------------------------------------- #
CHECKS = [
    ("frontmatter contract", check_frontmatter_contract),
    ("COVERAGE ↔ files sync", check_coverage_sync),
    ("chain-link integrity", check_chain_links),
    ("heading discipline", check_heading_discipline),
]


def main(argv: list[str] | None = None) -> int:
    global _SCOPE
    ap = argparse.ArgumentParser(description="Fast static checks for sanathanam story renders")
    ap.add_argument(
        "--dirty",
        action="store_true",
        help="scope story-file checks to git-status dirty files (default)",
    )
    ap.add_argument(
        "--full",
        action="store_true",
        help="force a full-corpus run (opt out of dirty-gated default)",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="alias for the default check run",
    )
    args = ap.parse_args(argv)
    if args.full:
        _SCOPE = None
    else:
        _SCOPE = _dirty_story_scope()
    if _SCOPE is None:
        print("  … scope: full corpus")
    else:
        print(f"  … dirty-gated: {len(_SCOPE)} story file(s)")

    total = 0
    for label, fn in CHECKS:
        failures = fn()
        if failures:
            total += len(failures)
            print(f"  ✗ {label}: {len(failures)} issue(s)")
            for f in failures[:5]:
                print(f"      {f}")
            if len(failures) > 5:
                print(f"      ... and {len(failures) - 5} more")
        else:
            print(f"  ✓ {label}")
    if total:
        print(f"\n✗ {total} static-check failure(s).", file=sys.stderr)
        return 1
    print("✓ All static checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
