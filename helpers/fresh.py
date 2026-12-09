#!/usr/bin/env python3
"""fresh: composite freshness gate for the federated master_query legs.

Runs the per-leg drift checks (sana per parva, katha, doc) and reports a
single verdict.  `--apply` rebuilds every stale leg (sana attach+embed,
katha full rebuild, doc index rebuild) — main-tree only.

Usage:
  fresh.py --check            # report per-leg drift (exit 1 if any stale/missing)
  fresh.py --apply            # rebuild all stale legs (idempotent)
  fresh.py --check --legs katha,sana

Exit codes: 0 all fresh / 1 stale or missing / 2 usage.
"""
import argparse
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402
import master_query  # noqa: E402 (leg paths + _freshness)
import doc_query  # noqa: E402 (DOC_DB, _doc_lines)

ROOT = parva_io.ROOT
DOC_DB = ROOT / "Parvas" / "database" / "doc_index.duckdb"
DOC_GLOBS = ("doc/design/**/*.md", "doc/procedures/**/*.md")

LEGS = ("sana", "katha", "doc")


def sana_legs():
    return master_query.sana_legs()


def leg_freshness(label):
    if label == "katha":
        return master_query._freshness(master_query.KATHA_DB)
    if label == "doc":
        return master_query._freshness(DOC_DB)
    # sana — freshness = all registered parvas fresh
    stale = False
    total = emb = 0
    for _p, _l, db in sana_legs():
        s, t, e = master_query._freshness(db)
        stale = stale or s
        total += t
        emb += e
    return stale, total, emb


def check(legs):
    rc = 0

    def _report(label, stale, total, emb):
        nonlocal rc
        detail = "rows=? (lock held — writer busy)" if total == -1 else f"rows={total} embedded={emb}"
        state = "STALE" if stale else "fresh"
        if stale:
            rc = 1
        print(f"  {label:10s} {detail} {state}")

    for label in legs:
        if label == "sana":
            for _p, _l, db in sana_legs():
                if not Path(db).exists():
                    print(f"  sana MISSING ({db})")
                    rc = 1
                    continue
                _report(label, *master_query._freshness(db))
            continue
        if label == "katha" and not Path(master_query.KATHA_DB).exists():
            print(f"  katha MISSING ({master_query.KATHA_DB})")
            rc = 1
            continue
        if label == "doc" and not Path(DOC_DB).exists():
            print(f"  doc MISSING ({DOC_DB})")
            rc = 1
            continue
        _report(label, *leg_freshness(label))
    return rc


def build_doc_index():
    """Rebuild the doc leg (lexical v1): doc_index(path, line_no, line_text)."""
    lines = doc_query._doc_lines()
    con = duckdb.connect(str(DOC_DB))
    try:
        con.execute("DROP TABLE IF EXISTS doc_index")
        con.execute(
            """CREATE TABLE doc_index (
                path VARCHAR,
                line_no INTEGER,
                line_text VARCHAR
            )"""
        )
        con.executemany(
            "INSERT INTO doc_index (path, line_no, line_text) VALUES (?, ?, ?)",
            lines,
        )
        con.execute("CREATE INDEX IF NOT EXISTS idx_doc_path ON doc_index(path)")
    finally:
        con.close()
    print(f"  doc index rebuilt: {len(lines)} lines")
    return 0


def apply_leg(label):
    if label == "sana":
        rc = 0
        for parva, _l, _db in sana_legs():
            print(f"── sana parva {parva} ──")
            r = subprocess.run(
                [sys.executable, str(Path(__file__).resolve().parent / "sana_fresh.py"),
                 "--apply", "--parva", str(parva)],
            )
            rc = rc or r.returncode
        return rc
    if label == "katha":
        print("── katha ──")
        return subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parent / "katha_fresh.py"),
             "--apply"],
        ).returncode
    if label == "doc":
        return build_doc_index()
    return 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--legs", default=None, help="comma list: sana,katha,doc")
    args = ap.parse_args()

    if not (args.check or args.apply):
        ap.print_help()
        return 2

    legs = list(LEGS)
    if args.legs:
        legs = [x.strip() for x in args.legs.split(",")]
        bad = set(legs) - set(LEGS)
        if bad:
            print(f"unknown leg(s): {sorted(bad)}", file=sys.stderr)
            return 2

    if args.check:
        print("freshness report:")
        return check(legs)

    # --apply
    rc = 0
    for label in legs:
        stale, _t, _e = leg_freshness(label)
        if not stale:
            print(f"{label}: already fresh — skipped")
            continue
        rc = rc or apply_leg(label)

    print("\nfinal freshness:")
    rc = rc or check(list(LEGS))
    return rc


if __name__ == "__main__":
    sys.exit(main())
