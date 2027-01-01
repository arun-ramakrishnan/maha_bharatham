#!/usr/bin/env python3
"""Fast static checks for sanathanam story renders (validation layer S2 v1).

Checks (proposal validation_layer_2026_12_14 §2.2 + OKF ontology_extension
checks 1–8):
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
  5. verbatim spot-audit — sample verse blockquote lines (default 200,
     `--spot-sample 0` for all) against the shlokas store cells using the
     shared story_quotes parser; full audits stay in render_resync/
     story_check/judge.
  6. reserved-file rules — COVERAGE.md ends with a newline, pipe-table
     column counts are consistent, and no stray files sit in stories/.
  7. structured citations — frontmatter `citations[]` semantic checks
     (range order, primary matches the file range, non-external refs resolve
     in shlokas.duckdb, at most one primary).
  8. ontology rosters — doc/okf/ontology.md `<!-- roster: ... -->` blocks,
     JSON-schema enums, and code registries agree (validators/ontology.py).
  9. OKF concept notes — generated doc/okf/concepts/<mode>/<scheme>/<concept>.md
     files tie two-way to live registries (validators/okf_concepts.py);
     skipped silently while the concepts directory is absent.

Usage:
  static_checks.py [--dirty | --full] [--check] [--spot-sample N]
  --dirty is the default (git porcelain scope of dirty story files);
  --full checks the whole corpus; git failure degrades to full.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
HELPERS = HERE.parent
ROOT = HELPERS.parent
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import parva_io  # noqa: E402
import story_check  # noqa: E402
import story_quotes  # noqa: E402
import validators.frontmatter_schema as fs  # noqa: E402
import validators.okf_concepts as okf_concepts  # noqa: E402
import validators.ontology as ontology  # noqa: E402
import validators.story_citations as story_citations  # noqa: E402
from validators.normalize_headings import SPEAKER_H2_RE  # noqa: E402

NAME_RE = re.compile(
    r"^([a-z][a-z0-9-]*)_(\d+)_(\d+)_(\d+)-(\d+)\.md$"
)
COVERAGE_ROW_RE = re.compile(
    r"^\|\s*([0-9.]+[–-][0-9.]+)\s*\|\s*([✅⏳⚠️])\s*\|\s*(\S+\.md)\s*\|$"
)
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
VERSE_HEAD_RE = re.compile(
    r"^(#{2,3}) (\d+)\.(\d+)\.(\d+)(?:[–-](\d+))?(?:\s+(.*)|$)", re.M
)
BRACKET_RE = re.compile(r"\[([^\]]+)\]\s*(?:†.*|\([^)]*\)\s*)*$")
SPOT_AUDIT_LIMIT = 200  # 0 means audit every verse quote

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
# 5. verbatim spot-audit                                                      #
# --------------------------------------------------------------------------- #
def _load_sanskrit_cells(parvas: set[int]) -> dict[tuple[int, int, int], str]:
    if not parvas:
        return {}
    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        placeholders = ",".join("?" for _ in parvas)
        rows = con.execute(
            f"SELECT parva, adhyaya, verse, sanskrit FROM shlokas "
            f"WHERE parva IN ({placeholders})",
            sorted(parvas),
        ).fetchall()
        return {(p, a, v): s for p, a, v, s in rows if s}
    finally:
        con.close()


def _sample_evenly(items: list, limit: int) -> list:
    if limit <= 0 or len(items) <= limit:
        return list(items)
    if limit == 1:
        return [items[0]]
    return [items[round(i * (len(items) - 1) / (limit - 1))] for i in range(limit)]


def check_verbatim_spot_audit(scope: set[Path] | None = None) -> list[str]:
    if scope is None:
        scope = _SCOPE
    bodies: list[tuple[Path, str]] = []
    parvas: set[int] = set()
    for p in _story_files(scope):
        body = fs.strip_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        bodies.append((p, body))
        parvas.update(int(m) for m in re.findall(r"^## (\d+)\.\d+\.\d+", body, re.M))
    cells = _load_sanskrit_cells(parvas)
    entries: list[tuple[Path, story_quotes.VerseQuote]] = []
    exceptions_by_dir: dict[Path, dict] = {}
    for p, body in bodies:
        if p.parent not in exceptions_by_dir:
            exceptions_by_dir[p.parent] = story_quotes.load_story_quote_exceptions(
                p.parent
            )
        for quote in story_quotes.parse_story_quotes(body, cells):
            entries.append((p, quote))
    sample = _sample_evenly(entries, SPOT_AUDIT_LIMIT)
    failures: list[str] = []
    for p, quote in sample:
        store = (cells.get(quote.key) or "").strip()
        if not store:
            continue
        if story_quotes.quote_matches_store(quote.text, store):
            continue
        if story_quotes.quote_exception_applies(
            exceptions_by_dir.get(p.parent, {}), p.name, quote, store
        ):
            continue
        failures.append(
            f"{_rel(p)}:{quote.line_no + 1}: blockquote drift at "
            f"{quote.parva}.{quote.adhyaya}.{quote.verse} "
            f"(render={story_quotes.normalize_verse(quote.text)[:90]!r} "
            f"store={story_quotes.normalize_verse(store)[:90]!r})"
        )
    return failures


# --------------------------------------------------------------------------- #
# 6. reserved-file rules                                                      #
# --------------------------------------------------------------------------- #
def check_reserved_file_rules(
    scope: set[Path] | None = None, root: Path | None = None
) -> list[str]:
    base = root or ROOT
    failures: list[str] = []
    stories_dirs = sorted(p for p in base.glob("Parvas/*/stories") if p.is_dir())
    for sdir in stories_dirs:
        cov = sdir / "COVERAGE.md"
        if cov.exists():
            raw = cov.read_bytes()
            if raw and not raw.endswith(b"\n"):
                failures.append(
                    f"{cov.relative_to(base).as_posix()}: file does not end with a newline"
                )
            # consecutive pipe-table blocks must keep a constant column count
            block_cols: int | None = None
            for lineno, line in enumerate(
                cov.read_text(encoding="utf-8", errors="replace").splitlines(), 1
            ):
                if line.lstrip().startswith("|"):
                    cols = line.count("|")
                    if block_cols is None:
                        block_cols = cols
                    elif cols != block_cols:
                        failures.append(
                            f"{cov.relative_to(base).as_posix()}:{lineno}: "
                            f"pipe-table column count {cols} != block header "
                            f"count {block_cols}"
                        )
                else:
                    block_cols = None
        for p in sorted(sdir.iterdir(), key=lambda q: q.name):
            if p.name == "COVERAGE.md":
                continue
            rel = p.relative_to(base).as_posix()
            if p.is_dir():
                failures.append(f"{rel}: unexpected directory in stories/")
            elif not NAME_RE.match(p.name):
                failures.append(f"{rel}: stray file in stories/")
    return failures




# --------------------------------------------------------------------------- #
# 7. structured citations                                                     #
# --------------------------------------------------------------------------- #
def _load_shlokas_keys() -> set[tuple[int, int, int]]:
    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        rows = con.execute("SELECT parva, adhyaya, verse FROM shlokas").fetchall()
    finally:
        con.close()
    return {(int(p), int(a), int(v)) for p, a, v in rows}


def check_structured_citations(scope: set[Path] | None = None) -> list[str]:
    if scope is None:
        scope = _SCOPE
    files = _story_files(scope)
    if not files:
        return []
    keys = _load_shlokas_keys()
    failures: list[str] = []
    for p in files:
        text = p.read_text(encoding="utf-8", errors="replace")
        fm = fs.parse_frontmatter(text)
        if fm is None or "citations" not in fm:
            continue
        for err in story_citations.validate_citations(fm, p, keys):
            failures.append(f"{_rel(p)}: {err}")
    return failures


# --------------------------------------------------------------------------- #
# 8. ontology roster / schema / registry parity                              #
# --------------------------------------------------------------------------- #
def ontology_roster_failures(
    ontology_text: str, schema_dir: Path | None = None
) -> list[str]:
    """Compare ontology.md rosters, schema enums, and code registries."""
    sdir = schema_dir or fs.SCHEMA_DIR
    failures: list[str] = []
    rosters = ontology.parse_rosters(ontology_text)
    observed = parva_io.observed_upaparvas()
    registered = {
        parva: set(slugs) for parva, slugs in parva_io.UPAPARVA_REGISTRY.items()
    }
    for parva in sorted(set(observed) | set(registered)):
        extra = sorted(observed.get(parva, set()) - registered.get(parva, set()))
        stale = sorted(registered.get(parva, set()) - observed.get(parva, set()))
        if extra:
            failures.append(
                f"UPAPARVA_REGISTRY parva {parva}: missing observed slug(s) {extra!r}"
            )
        if stale:
            failures.append(
                f"UPAPARVA_REGISTRY parva {parva}: registered slug(s) not in stories {stale!r}"
            )
    expected = {
        "parva_names": list(parva_io.PARVA_SHORTS),
        "upaparva_names": list(parva_io.UPAPARVA_SLUGS),
        "node_types": list(ontology.NODE_TYPES),
        "edge_types": list(ontology.EDGE_TYPES),
        "section_kinds": list(ontology.SECTION_KINDS),
        "citation_kinds": list(ontology.CITATION_KINDS),
        "apparatus_kinds": list(ontology.APPARATUS_KINDS),
    }
    for name in ontology.ROSTER_NAMES:
        got = rosters.get(name)
        if got is None:
            failures.append(f"ontology.md: missing roster marker {name!r}")
        elif got != expected[name]:
            failures.append(
                f"ontology.md roster {name!r} != code registry "
                f"(doc={got!r} code={expected[name]!r})"
            )
    extra = sorted(set(rosters) - set(ontology.ROSTER_NAMES))
    if extra:
        failures.append(f"ontology.md: unknown roster marker(s) {extra!r}")
    try:
        story_schema = json.loads((sdir / "story.v1.json").read_text(encoding="utf-8"))
        app_schema = json.loads((sdir / "apparatus.v1.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        failures.append(f"schema read failed under {sdir}: {exc}")
        return failures
    checks = [
        (
            "story.v1.json parva enum",
            story_schema.get("properties", {}).get("parva", {}).get("enum"),
            expected["parva_names"],
        ),
        (
            "apparatus.v1.json parva enum",
            app_schema.get("properties", {}).get("parva", {}).get("enum"),
            expected["parva_names"],
        ),
        (
            "story.v1.json citations[].kind enum",
            story_schema.get("properties", {})
            .get("citations", {})
            .get("items", {})
            .get("properties", {})
            .get("kind", {})
            .get("enum"),
            expected["citation_kinds"],
        ),
        (
            "apparatus.v1.json kind enum",
            app_schema.get("properties", {}).get("kind", {}).get("enum"),
            expected["apparatus_kinds"],
        ),
    ]
    for label, got, want in checks:
        if got != want:
            failures.append(f"{label} != code registry (schema={got!r} code={want!r})")
    return failures


def check_ontology_rosters(scope: set[Path] | None = None) -> list[str]:
    path = ROOT / "doc" / "okf" / "ontology.md"
    if not path.exists():
        return ["doc/okf/ontology.md: missing ontology document"]
    return ontology_roster_failures(path.read_text(encoding="utf-8"))


def check_okf_concept_notes(scope: set[Path] | None = None) -> list[str]:
    failures = okf_concepts.check_concept_notes()
    if not failures:
        return []
    rel_dir = okf_concepts.CONCEPT_DIR.relative_to(ROOT)
    return [f"{rel_dir}: {failure}" for failure in failures]


# --------------------------------------------------------------------------- #
# driver                                                                      #
# --------------------------------------------------------------------------- #
CHECKS = [
    ("frontmatter contract", check_frontmatter_contract),
    ("COVERAGE ↔ files sync", check_coverage_sync),
    ("chain-link integrity", check_chain_links),
    ("heading discipline", check_heading_discipline),
    ("verbatim spot-audit", check_verbatim_spot_audit),
    ("reserved-file rules", check_reserved_file_rules),
    ("structured citations", check_structured_citations),
    ("ontology rosters", check_ontology_rosters),
    ("OKF concept notes", check_okf_concept_notes),
]


def main(argv: list[str] | None = None) -> int:
    global _SCOPE, SPOT_AUDIT_LIMIT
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
    ap.add_argument(
        "--ontology-only",
        action="store_true",
        help="run only checks 8–9 (UPAPARVA_REGISTRY / ontology.md / concept notes parity)",
    )
    ap.add_argument(
        "--spot-sample",
        type=int,
        default=SPOT_AUDIT_LIMIT,
        metavar="N",
        help="check5 verse-quote sample size (default 200; 0 = all quotes)",
    )
    args = ap.parse_args(argv)
    SPOT_AUDIT_LIMIT = args.spot_sample
    if args.full:
        _SCOPE = None
    else:
        _SCOPE = _dirty_story_scope()
    if _SCOPE is None:
        print("  … scope: full corpus")
    else:
        print(f"  … dirty-gated: {len(_SCOPE)} story file(s)")

    total = 0
    for label, fn in (CHECKS[-2:] if args.ontology_only else CHECKS):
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
