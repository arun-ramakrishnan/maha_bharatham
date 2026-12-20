#!/usr/bin/env python3
"""Deterministic OKF concept-note generator + two-way drift check.

Concept notes render the live ontology registries as one Markdown note per
value under doc/okf/concepts/<mode>/<scheme>/<concept>.md, using the
repository's four reading modes:

  shloka   canonical verse / structural / apparatus concepts
  katha    story render / section / verdict concepts
  parva    book-level concepts and 18 parva names
  upaparva sub-book concepts and currently observed upaparva slugs

The generated tree is a rendering, never a second source of truth:
doc/okf/ontology.md and the code registries in helpers/validators/ontology.py
and helpers/parva_io.py remain authoritative.

Usage:
  okf_concepts.py              # dry-run: report expected notes
  okf_concepts.py --apply      # emit notes and prune stale note files
  okf_concepts.py --check      # two-way check (missing/extra/duplicate/drift)
  okf_concepts.py --emit-doc   # rewrite doc/okf/concept_keys.md
  okf_concepts.py --check-doc  # verify concept_keys.md is current
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
HELPERS = HERE.parent
ROOT = HELPERS.parent
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import parva_io  # noqa: E402
from validators import ontology  # noqa: E402
from validators.frontmatter_schema import emit_key_doc  # noqa: E402

SCHEMA_PATH = ROOT / "doc" / "okf" / "concept.v1.json"
CONCEPT_DIR = ROOT / "doc" / "okf" / "concepts"
KEYS_DOC = ROOT / "doc" / "okf" / "concept_keys.md"
GENERATOR_BY = "okf_concepts.py/v1"
SCHEME_ORDER = (
    "node_type",
    "edge_type",
    "section_kind",
    "citation_kind",
    "apparatus_kind",
    "parva",
    "upaparva",
)
MODE_ORDER = ("shloka", "katha", "parva", "upaparva")

# mode + mapped_store per node/edge concept. source_ref is the live registry
# where the vocabulary itself is defined.
_NODE_META = {
    "parva": (
        "parva",
        "Parvas/database/shlokas.duckdb + katha.duckdb",
    ),
    "upaparva": (
        "upaparva",
        "story frontmatter upaparva + shlokas.duckdb",
    ),
    "adhyaya": (
        "shloka",
        "shlokas.duckdb + katha.duckdb (adhyaya)",
    ),
    "verse": (
        "shloka",
        "Parvas/database/shlokas.duckdb (shlokas)",
    ),
    "shloka_chunk": (
        "shloka",
        "Parvas/database/shlokas.duckdb (shloka_chunks)",
    ),
    "story": (
        "katha",
        "Parvas/*/stories/*.md + doc/okf/story.v1.json",
    ),
    "story_section": (
        "katha",
        "Parvas/database/katha.duckdb (sections)",
    ),
    "apparatus_note": (
        "shloka",
        "katha.duckdb (apparatus) + doc/okf/apparatus.v1.json",
    ),
    "judge_verdict": (
        "katha",
        "doc/improvements/bulk_judge/bulkjudge_*.json",
    ),
}
_EDGE_META = {
    "contains": (
        "shloka",
        "shlokas.duckdb grouping keys (parva, upaparva, adhyaya, verse)",
    ),
    "renders": (
        "katha",
        "story frontmatter citations[] kind=primary",
    ),
    "cites": (
        "katha",
        "story frontmatter citations[] kind=claim + katha.duckdb story_citations",
    ),
    "quotes": (
        "katha",
        "story blockquote verse markers + katha.duckdb story_citations",
    ),
    "cross_references": (
        "katha",
        "story Markdown Chain lines + What Comes Next",
    ),
    "variant_of": (
        "shloka",
        "apparatus recension notes + story citations[] recension/bori_ce",
    ),
    "has_apparatus": (
        "shloka",
        "katha.duckdb apparatus + doc/okf/apparatus.v1.json",
    ),
    "reviewed_by": (
        "katha",
        "doc/improvements/bulk_judge/bulkjudge_*.json + judge_ledger.py",
    ),
}


def _records_for_scheme(scheme: str) -> list[dict]:
    if scheme == "node_type":
        records = []
        for concept in ontology.NODE_TYPES:
            mode, mapped = _NODE_META[concept]
            records.append(
                _record(
                    mode,
                    scheme,
                    concept,
                    "helpers/validators/ontology.py::NODE_TYPES",
                    mapped,
                )
            )
        return records
    if scheme == "edge_type":
        records = []
        for concept in ontology.EDGE_TYPES:
            mode, mapped = _EDGE_META[concept]
            records.append(
                _record(
                    mode,
                    scheme,
                    concept,
                    "helpers/validators/ontology.py::EDGE_TYPES",
                    mapped,
                )
            )
        return records
    if scheme == "section_kind":
        return [
            _record(
                "katha",
                scheme,
                concept,
                "helpers/validators/ontology.py::SECTION_KINDS",
                "katha.duckdb sections.section_kind",
            )
            for concept in ontology.SECTION_KINDS
        ]
    if scheme == "citation_kind":
        return [
            _record(
                "katha",
                scheme,
                concept,
                "helpers/validators/ontology.py::CITATION_KINDS",
                "story frontmatter citations[].kind + katha.duckdb story_citations.relation",
            )
            for concept in ontology.CITATION_KINDS
        ]
    if scheme == "apparatus_kind":
        return [
            _record(
                "shloka",
                scheme,
                concept,
                "helpers/validators/ontology.py::APPARATUS_KINDS",
                "katha.duckdb apparatus.kind + doc/okf/apparatus.v1.json",
            )
            for concept in ontology.APPARATUS_KINDS
        ]
    if scheme == "parva":
        return [
            _record(
                "parva",
                scheme,
                concept,
                "helpers/parva_io.py::PARVA_REGISTRY",
                "PARVA_REGISTRY + shlokas.duckdb.parva + katha.duckdb.parva",
            )
            for concept in parva_io.PARVA_SHORTS
        ]
    if scheme == "upaparva":
        return [
            _record(
                "upaparva",
                scheme,
                concept,
                "helpers/parva_io.py::UPAPARVA_REGISTRY",
                "story frontmatter upaparva + shlokas.duckdb.upaparva"
                + (
                    f" (parva: {owner})"
                    if (owner := parva_io.upaparva_parva(concept))
                    else ""
                ),
            )
            for concept in parva_io.UPAPARVA_SLUGS
        ]
    raise ValueError(f"unknown concept scheme: {scheme}")


def _record(
    mode: str,
    scheme: str,
    concept: str,
    source_ref: str,
    mapped_store: str,
) -> dict:
    if mode not in MODE_ORDER:
        raise ValueError(f"unknown concept mode: {mode}")
    return {
        "type": "concept",
        "mode": mode,
        "scheme": scheme,
        "concept": concept,
        "normalized_name": concept,
        "permalink": f"/concepts/{mode}/{scheme}/{concept}",
        "tags": [
            "ontology/concept",
            f"mode/{mode}",
            f"scheme/{scheme}",
        ],
        "source_ref": source_ref,
        "mapped_store": mapped_store,
        "generated": {"by": GENERATOR_BY},
    }


def expected_records() -> list[dict]:
    """Return all expected concept records in deterministic scheme order."""
    records: list[dict] = []
    for scheme in SCHEME_ORDER:
        records.extend(_records_for_scheme(scheme))
    return records


def concept_relpath(record: dict) -> Path:
    return Path(record["mode"]) / record["scheme"] / f"{record['concept']}.md"


def render_note(record: dict) -> str:
    """Render one deterministic concept Markdown note."""
    yaml_block = yaml.safe_dump(
        record,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
        width=1000,
    ).rstrip()
    body = (
        f"# {record['concept']}\n"
        "\n"
        f"OKF ontology concept `{record['concept']}` — scheme "
        f"`{record['scheme']}`, mode `{record['mode']}`.\n"
        "\n"
        f"- Source registry: `{record['source_ref']}`\n"
        f"- Mapped store: `{record['mapped_store']}`\n"
        "\n"
        "Generated from live code registries; edit the registry and rerun\n"
        "`python3 helpers/validators/okf_concepts.py --apply`.\n"
    )
    return f"---\n{yaml_block}\n---\n\n{body}"


def apply_concept_notes(out_dir: Path = CONCEPT_DIR) -> tuple[list[Path], list[Path]]:
    """Emit expected notes, prune stale note files, and clean empty dirs."""
    expected = {concept_relpath(rec): rec for rec in expected_records()}
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for rel, rec in expected.items():
        path = out_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_note(rec), encoding="utf-8")
        written.append(path)
    pruned: list[Path] = []
    for path in sorted(out_dir.rglob("*.md")):
        rel = path.relative_to(out_dir)
        if rel not in expected:
            path.unlink()
            pruned.append(path)
    for directory in sorted(
        (p for p in out_dir.rglob("*") if p.is_dir()),
        key=lambda p: len(p.parts),
        reverse=True,
    ):
        try:
            directory.rmdir()
        except OSError:
            pass
    return sorted(written), sorted(pruned)


def load_schema(schema_path: Path = SCHEMA_PATH) -> dict:
    return json.loads(schema_path.read_text(encoding="utf-8"))


def validate_concept_record(record: dict, schema_path: Path = SCHEMA_PATH) -> list[str]:
    """Return jsonschema errors for one concept record."""
    from jsonschema import Draft202012Validator

    validator = Draft202012Validator(load_schema(schema_path))
    errors: list[str] = []
    for err in sorted(
        validator.iter_errors(record),
        key=lambda e: [str(p) for p in e.absolute_path],
    ):
        loc = ".".join(str(p) for p in err.absolute_path) or "(root)"
        errors.append(f"{loc}: {err.message}")
    return errors


def _parse_note_frontmatter(path: Path) -> tuple[dict | None, str | None]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---\n"):
        return None, "missing frontmatter"
    end = text.find("\n---\n", 4)
    if end == -1:
        return None, "unterminated frontmatter"
    raw = text[4:end]
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        return None, f"invalid YAML frontmatter: {exc}"
    if not isinstance(data, dict):
        return None, "frontmatter is not a mapping"
    return data, None


def check_concept_notes(
    out_dir: Path = CONCEPT_DIR,
    schema_path: Path = SCHEMA_PATH,
) -> list[str]:
    """Two-way check of generated notes against live registries.

    Returns [] silently while the generated directory is absent so a fresh
    clone without tracked notes stays green.
    """
    if not out_dir.exists():
        return []
    expected = {concept_relpath(rec): rec for rec in expected_records()}
    actual = sorted(
        p.relative_to(out_dir) for p in out_dir.rglob("*.md") if p.is_file()
    )
    errors: list[str] = []
    seen_identities: dict[tuple, Path] = {}
    expected_rel = {rel.as_posix(): rec for rel, rec in expected.items()}

    for rel in actual:
        full = out_dir / rel
        rel_s = rel.as_posix()
        data, parse_err = _parse_note_frontmatter(full)
        if parse_err:
            errors.append(f"{rel_s}: {parse_err}")
            continue
        schema_errors = validate_concept_record(data, schema_path)
        for err in schema_errors:
            errors.append(f"{rel_s}: {err}")
        identity = (data.get("mode"), data.get("scheme"), data.get("concept"))
        if identity in seen_identities:
            errors.append(
                f"{rel_s}: duplicate concept identity {identity!r} "
                f"(also {seen_identities[identity].as_posix()})"
            )
        else:
            seen_identities[identity] = rel
        if rel_s not in expected_rel:
            errors.append(f"{rel_s}: unexpected extra concept note")
            continue
        want = expected_rel[rel_s]
        if data != want:
            differences = sorted(
                key
                for key in set(data) | set(want)
                if data.get(key) != want.get(key)
            )
            errors.append(
                f"{rel_s}: concept drift in {', '.join(differences)} "
                "(run okf_concepts.py --apply)"
            )
        if identity != (
            want["mode"],
            want["scheme"],
            want["concept"],
        ):
            errors.append(
                f"{rel_s}: identity does not match path "
                f"(mode={data.get('mode')!r} scheme={data.get('scheme')!r} "
                f"concept={data.get('concept')!r})"
            )

    actual_set = {rel.as_posix() for rel in actual}
    for rel_s in sorted(expected_rel):
        if rel_s not in actual_set:
            errors.append(f"{rel_s}: missing concept note (run okf_concepts.py --apply)")
    return errors


def emit_doc() -> str:
    return emit_key_doc(
        load_schema(),
        heading="Concept metadata keys (GENERATED)",
        command="python3 helpers/validators/okf_concepts.py --emit-doc",
        source="doc/okf/concept.v1.json",
    )


def check_doc() -> int:
    if not KEYS_DOC.exists():
        print(f"missing {KEYS_DOC.relative_to(ROOT)} (run --emit-doc)", file=sys.stderr)
        return 1
    if KEYS_DOC.read_text(encoding="utf-8") != emit_doc():
        print(
            f"{KEYS_DOC.relative_to(ROOT)} is stale (run --emit-doc)",
            file=sys.stderr,
        )
        return 1
    print(f"keys doc up to date: {KEYS_DOC.relative_to(ROOT)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="emit notes and prune stale files")
    ap.add_argument("--check", action="store_true", help="two-way drift check")
    ap.add_argument("--emit-doc", action="store_true", help="regenerate concept_keys.md")
    ap.add_argument("--check-doc", action="store_true", help="verify concept_keys.md")
    args = ap.parse_args(argv)

    if args.emit_doc:
        KEYS_DOC.parent.mkdir(parents=True, exist_ok=True)
        KEYS_DOC.write_text(emit_doc(), encoding="utf-8")
        print(f"wrote {KEYS_DOC.relative_to(ROOT)}")
        return 0
    if args.check_doc:
        return check_doc()
    if args.apply:
        written, pruned = apply_concept_notes()
        print(
            f"wrote {len(written)} concept note(s) under "
            f"{CONCEPT_DIR.relative_to(ROOT)}; pruned {len(pruned)} stale"
        )
        return 0
    if args.check:
        if not CONCEPT_DIR.exists():
            print(
                f"concept notes absent at {CONCEPT_DIR.relative_to(ROOT)} (skipped)",
                file=sys.stderr,
            )
            return 0
        failures = check_concept_notes()
        if failures:
            print(
                f"✗ concept notes: {len(failures)} issue(s)",
                file=sys.stderr,
            )
            for failure in failures:
                print(f"    {failure}", file=sys.stderr)
            return 1
        print(
            f"✓ concept notes: {len(expected_records())} note(s) match "
            f"live registries"
        )
        return 0
    records = expected_records()
    print(
        f"dry-run: {len(records)} concept note(s) expected under "
        f"{CONCEPT_DIR.relative_to(ROOT)} (use --apply to emit)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
