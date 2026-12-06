#!/usr/bin/env python3
"""sana-fresh: refresh the sanathanam corpus index (search-fresh equivalent).

Pipeline: attach Sanskrit from OCR slices → embed rows still missing a
vector via the served bge-m3 Q8_0 leg.

Usage:
  sana_fresh.py --check [--parva N]   # report drift (exit 0 fresh / 1 stale)
  sana_fresh.py --apply [--parva N]   # attach + embed (idempotent)

Single-writer: the duckdb file takes one writer. If another process holds
the lock (e.g. a background embed), --apply refuses and points at the PID.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402

# Scripts live in the per-parva directory (Parvas/<Name>_Parva/).
def _scripts(parva):
    _, pdir, _ = parva_io.parva_info(parva)
    return pdir / "attach_sanskrit.py", pdir / "embed_verses.py"

DB = None


def db_connect(ro=False):
    try:
        return duckdb.connect(str(DB), read_only=ro)
    except duckdb.IOException as e:
        print(f"duckdb {'read-only ' if ro else ''}attach failed ({DB}) — writer lock held:")
        print(f"  {e}")
        print("hint: wait for the background embed/attach to finish, then retry.")
        sys.exit(1)


def check(db):
    total = db.execute("SELECT COUNT(*) FROM verses").fetchone()[0]
    sk_missing = db.execute(
        "SELECT COUNT(*) FROM verses WHERE sanskrit IS NULL OR sanskrit = ''"
    ).fetchone()[0]
    emb_missing = db.execute(
        "SELECT COUNT(*) FROM verses WHERE embedding IS NULL"
    ).fetchone()[0]
    return total, sk_missing, emb_missing


def main():
    global DB
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="report drift only")
    ap.add_argument("--apply", action="store_true", help="run attach + embed")
    ap.add_argument("--parva", type=int, default=1)
    args = ap.parse_args()

    try:
        _short, _dir, DB = parva_io.parva_info(args.parva)
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)

    if not (args.check or args.apply):
        ap.print_help()
        sys.exit(2)

    db = db_connect(ro=True)
    total, sk_missing, emb_missing = check(db)
    db.close()

    print(f"verses={total} sanskrit_missing={sk_missing} embedding_missing={emb_missing}")
    fresh = sk_missing == 0 and emb_missing == 0

    if args.check:
        sys.exit(0 if fresh else 1)

    if fresh:
        print("already fresh — nothing to do")
        sys.exit(0)

    # --apply: writer path
    if emb_missing:
        try:
            w = duckdb.connect(str(DB))
            w.close()
        except duckdb.IOException as e:
            print(f"REFUSED: duckdb writer lock held ({e})")
            print("wait for the background embed to finish, then retry")
            sys.exit(1)

    attach_script, embed_script = _scripts(args.parva)

    if sk_missing:
        print("── attach_sanskrit.py ──")
        subprocess.run(
            [sys.executable, str(attach_script), "--parva", str(args.parva)], check=True
        )

    if emb_missing:
        print("── embed_verses.py ──")
        subprocess.run(
            [sys.executable, str(embed_script), "--parva", str(args.parva)], check=True
        )

    db = db_connect(ro=True)
    total, sk_missing, emb_missing = check(db)
    db.close()
    print(f"final: verses={total} sanskrit_missing={sk_missing} embedding_missing={emb_missing}")
    sys.exit(0 if sk_missing == 0 and emb_missing == 0 else 1)


if __name__ == "__main__":
    main()
