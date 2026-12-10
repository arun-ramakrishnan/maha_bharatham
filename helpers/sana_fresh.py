#!/usr/bin/env python3
"""sana-fresh: refresh the unified shloka store (search-fresh equivalent).

Freshness = every shloka row has sanskrit + a bge-m3 vector.  --apply
fills missing vectors via helpers/embed_alt.py --unified (served bge
:8734).  Sanskrit gaps are ingestion-side (per-parva OCR slices, now
archived under Parvas/legacy/) — reported, not auto-fixed here.

Usage:
  sana_fresh.py --check [--parva N]   # report drift (exit 0 fresh / 1 stale)
  sana_fresh.py --apply [--parva N]   # embed missing vectors (idempotent)

Single-writer: the duckdb file takes one writer. If another process holds
the lock (e.g. a background embed), --apply refuses and points at the PID.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

DB = parva_io.SHLOKAS_DB


def db_connect(ro=False):
    try:
        return duckdb.connect(str(DB), read_only=ro)
    except duckdb.IOException as e:
        print(f"duckdb {'read-only ' if ro else ''}attach failed ({DB}) — writer lock held:")
        print(f"  {e}")
        print("hint: wait for the background embed/attach to finish, then retry.")
        sys.exit(1)


import embed_cache as _ec  # noqa: E402  (hash-only dep, after parva_io insert)


def check(db):
    total = db.execute("SELECT COUNT(*) FROM shlokas").fetchone()[0]
    sk_missing = db.execute(
        "SELECT COUNT(*) FROM shlokas WHERE sanskrit IS NULL OR sanskrit = ''"
    ).fetchone()[0]
    emb_missing = db.execute(
        "SELECT COUNT(*) FROM shlokas WHERE embedding IS NULL"
    ).fetchone()[0]
    return total, sk_missing, emb_missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="report drift only")
    ap.add_argument("--apply", action="store_true", help="embed missing vectors")
    ap.add_argument("--parva", type=int, default=0, help="0 = whole store")
    args = ap.parse_args()

    if not (args.check or args.apply):
        ap.print_help()
        sys.exit(2)

    db = db_connect(ro=True)
    total, sk_missing, emb_missing = check(db)
    db.close()

    print(f"shlokas={total} sanskrit_missing={sk_missing} embedding_missing={emb_missing}")
    # Gate on VECTOR gaps only: sanskrit gaps are ingestion-side (per-parva
    # sources archived under Parvas/legacy/) and cannot be filled here —
    # reported as info, never gate-failing (a permanently-red gate is noise).
    fresh = emb_missing == 0

    if args.check:
        sys.exit(0 if fresh else 1)

    if fresh:
        print("already fresh — nothing to do")
        sys.exit(0)

    if sk_missing:
        print(
            f"note: {sk_missing} rows lack sanskrit (ingestion-side, "
            "per-parva sources archived under Parvas/legacy/) — embedding proceeds"
        )

    # --apply: fill vectors via the unified embed path (bge :8734)
    try:
        w = duckdb.connect(str(DB))
        w.close()
    except duckdb.IOException as e:
        print(f"REFUSED: duckdb writer lock held ({e})")
        print("wait for the background embed to finish, then retry")
        sys.exit(1)

    cmd = [sys.executable, str(Path(__file__).resolve().parent / "embed_alt.py"),
           "--unified", "--parva", str(args.parva), "--port", "8734", "--column", "embedding"]
    print("──", " ".join(cmd), "──")
    subprocess.run(cmd, check=True)

    db = db_connect(ro=True)
    total, sk_missing, emb_missing = check(db)
    db.close()
    print(f"final: shlokas={total} sanskrit_missing={sk_missing} embedding_missing={emb_missing}")
    sys.exit(0 if emb_missing == 0 else 1)


if __name__ == "__main__":
    main()
