#!/usr/bin/env python3
"""Validator + generated keys doc for chapter apparatus metadata.

Store-quality S3/S4 (store_quality_checks_2026_12_19): the apparatus table in
Parvas/database/katha.duckdb is a DB-derived search index, not an OKF source
tree. This validator checks its rows against doc/okf/apparatus.v1.json while
keeping DuckDB as the serving source (no per-chapter note files).

- schema: doc/okf/apparatus.v1.json (Draft 2020-12)
- doc:    doc/okf/apparatus_keys.md (GENERATED from the schema; never hand-edit)

Usage:
  apparatus_schema.py --emit-doc          # rewrite apparatus_keys.md from schema
  apparatus_schema.py --check-doc         # verify keys doc is up to date
  apparatus_schema.py --validate-store    # validate all katha.duckdb apparatus rows
  apparatus_schema.py RECORD.json [...]   # validate JSON record(s) or JSON list
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
HELPERS = HERE.parent
ROOT = HELPERS.parent
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import parva_io  # noqa: E402
from validators.frontmatter_schema import emit_key_doc  # noqa: E402

SCHEMA_PATH = ROOT / "doc" / "okf" / "apparatus.v1.json"
KEYS_DOC = ROOT / "doc" / "okf" / "apparatus_keys.md"
DEFAULT_DB = ROOT / "Parvas" / "database" / "katha.duckdb"

_VALIDATOR = None


def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def load_validator():
    global _VALIDATOR
    if _VALIDATOR is None:
        from jsonschema import Draft202012Validator

        _VALIDATOR = Draft202012Validator(load_schema())
    return _VALIDATOR


def record_from_row(row: dict) -> dict:
    """Map a katha.duckdb apparatus row to the apparatus.v1 metadata shape."""
    parva = row["parva"]
    if isinstance(parva, int):
        if parva not in parva_io.PARVA_MAP:
            raise ValueError(f"parva {parva} not registered in helpers/parva_io.py")
        parva = parva_io.PARVA_MAP[parva][1]
    record = {
        "type": "addendum",
        "kind": row["kind"],
        "parva": parva,
        "upaparva": row.get("upaparva"),
        "adhyaya": row["adhyaya"],
        "verse_start": row.get("verse_lo", row.get("verse_start")),
        "verse_end": row.get("verse_hi", row.get("verse_end")),
        "title": row["title"],
        "status": "stable",
    }
    if row.get("recension"):
        record["recension"] = row["recension"]
    return record


def validate_record(data: dict) -> list[str]:
    """Return validation errors for one apparatus metadata record."""
    errors: list[str] = []
    validator = load_validator()
    for err in sorted(
        validator.iter_errors(data),
        key=lambda e: [str(p) for p in e.absolute_path],
    ):
        loc = ".".join(str(p) for p in err.absolute_path) or "<root>"
        errors.append(f"{loc}: {err.message}")
    vs = data.get("verse_start")
    ve = data.get("verse_end")
    if isinstance(vs, int) and isinstance(ve, int) and ve < vs:
        errors.append("verse_end: must be >= verse_start")
    return errors


def validate_records(records: list[dict]) -> list[str]:
    failures: list[str] = []
    for idx, rec in enumerate(records):
        for err in validate_record(rec):
            label = (
                f"{rec.get('parva')}.{rec.get('adhyaya')} "
                f"{rec.get('kind')} #{idx}"
            )
            failures.append(f"{label}: {err}")
    return failures


def validate_store(db_path: Path = DEFAULT_DB) -> tuple[int, list[str]]:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        cur = con.execute(
            "SELECT parva, kind, adhyaya, verse_lo, verse_hi, upaparva, title "
            "FROM apparatus"
        )
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
    finally:
        con.close()
    failures: list[str] = []
    for raw in rows:
        row = dict(zip(cols, raw))
        try:
            rec = record_from_row(row)
        except ValueError as exc:
            failures.append(f"row {row}: {exc}")
            continue
        for err in validate_record(rec):
            failures.append(f"{row['parva']}.{row['adhyaya']} {row['kind']}: {err}")
    return len(rows), failures


def emit_doc() -> str:
    return emit_key_doc(
        load_schema(),
        heading="Apparatus metadata keys (GENERATED)",
        command="python3 helpers/validators/apparatus_schema.py --emit-doc",
        source="doc/okf/apparatus.v1.json",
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


def _validate_json_file(path: Path) -> tuple[int, list[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    records = data if isinstance(data, list) else [data]
    failures = validate_records(records)
    return len(records), [f"{path}: {f}" for f in failures]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--emit-doc", action="store_true", help="regenerate keys doc")
    ap.add_argument("--check-doc", action="store_true", help="verify keys doc current")
    ap.add_argument(
        "--validate-store",
        action="store_true",
        help="validate all apparatus rows in katha.duckdb",
    )
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help="katha.duckdb path")
    ap.add_argument("records", nargs="*", help="JSON record file(s) to validate")
    args = ap.parse_args(argv)
    if args.emit_doc:
        KEYS_DOC.write_text(emit_doc(), encoding="utf-8")
        print(f"wrote {KEYS_DOC.relative_to(ROOT)}")
        return 0
    if args.check_doc:
        return check_doc()
    if args.validate_store:
        count, failures = validate_store(args.db)
        if failures:
            print(
                f"✗ apparatus schema: {len(failures)} issue(s) across {count} row(s)",
                file=sys.stderr,
            )
            for f in failures[:20]:
                print(f"    {f}", file=sys.stderr)
            if len(failures) > 20:
                print(f"    ... and {len(failures) - 20} more", file=sys.stderr)
            return 1
        print(f"✓ apparatus schema: {count} row(s) match {SCHEMA_PATH.relative_to(ROOT)}")
        return 0
    if not args.records:
        ap.print_help()
        return 2
    total = 0
    failures: list[str] = []
    for raw in args.records:
        count, errs = _validate_json_file(Path(raw))
        total += count
        failures.extend(errs)
    if failures:
        print(f"✗ apparatus schema: {len(failures)} issue(s)", file=sys.stderr)
        for f in failures:
            print(f"    {f}", file=sys.stderr)
        return 1
    print(f"✓ apparatus schema: {total} record(s) valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())
