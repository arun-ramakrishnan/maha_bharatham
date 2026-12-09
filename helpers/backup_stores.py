#!/usr/bin/env python3
"""backup_stores — zstd recovery points for the sanathanam DuckDB stores.

Findata model (helpers/maintenance/db_maint.py): PRE-MUTATION recovery
points. For each store: open read-only, CHECKPOINT (flush the WAL into
the main file — needs no writer), close, copy, zstd-compress. A store
another process holds open (running rebuild/embed) raises IOException
on connect — that is a normal "busy", logged and skipped, never a
backup failure.

Layout (mirrors findata db-backup/):
  Parvas/db-backup/<name>_backup.db.zst      last-good, overwritten
  Parvas/db-backup/history/<name>_<ts>.zst   timestamped, last N kept

Usage:
  python3 helpers/backup_stores.py             # backup all stores
  python3 helpers/backup_stores.py --keep 5    # history depth (default 3)
  python3 helpers/backup_stores.py --verify    # also test-decompress each

Makefile: `make db-backup`. Run BEFORE any bulk mutation (re-embed,
rebuild, parva ingest) — the whole point is surviving corruption of a
store that cost hours of embed work.
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKUP_DIR = ROOT / "Parvas" / "db-backup"
HISTORY_KEEP = 3

# discovered: every active store under Parvas/ (legacy/ excluded)
def discover_stores():
    hits = sorted(set(ROOT.glob("Parvas/*.duckdb"))
                  | set(ROOT.glob("Parvas/database/*.duckdb")))
    return [p for p in hits if "legacy" not in p.parts]


def backup_one(src: Path, keep: int, verify: bool, backup_dir: Path) -> bool:
    import duckdb

    backup_dir.mkdir(parents=True, exist_ok=True)
    (backup_dir / "history").mkdir(exist_ok=True)
    dst = backup_dir / f"{src.stem}_backup.db"
    try:
        con = duckdb.connect(str(src), read_only=True)
    except duckdb.IOException as e:
        print(f"  SKIP {src.name}: busy (writer holds it): {e}")
        return False
    try:
        try:
            con.execute("CHECKPOINT;")  # merge WAL into the main file
        except duckdb.Error as e:
            print(f"  {src.name}: read-only CHECKPOINT failed ({e}); "
                  f"copying as-is")
    finally:
        con.close()
    tmp = dst.with_suffix(".db.tmp")
    tmp.write_bytes(src.read_bytes())
    zst = Path(str(dst) + ".zst")
    subprocess.run(["zstd", "-f", "-q", "-9", "-o", str(zst), str(tmp)],
                   check=True)
    tmp.unlink()
    ts = time.strftime("%Y%m%d_%H%M%S")
    hist = backup_dir / "history" / f"{src.stem}_{ts}.db.zst"
    hist.write_bytes(zst.read_bytes())
    if verify:
        subprocess.run(["zstd", "-t", str(zst)], check=True)
    for old in sorted((backup_dir / "history").glob(f"{src.stem}_*.db.zst"))[
        :-keep
    ]:
        old.unlink()
    mb = zst.stat().st_size / 1e6
    print(f"  {src.name} -> {zst.name} ({mb:.1f} MB) + history/{hist.name}")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--keep", type=int, default=HISTORY_KEEP,
                    help="timestamped history copies per store")
    ap.add_argument("--verify", action="store_true",
                    help="test-decompress each archive after writing")
    ap.add_argument("--out", type=Path, default=BACKUP_DIR,
                    help="backup directory (default Parvas/db-backup/; "
                         "make snapshot passes db-backups/)")
    args = ap.parse_args()
    stores = discover_stores()
    if not stores:
        sys.exit("no active stores found under Parvas/")
    out_dir = args.out if args.out.is_absolute() else ROOT / args.out
    print(f"backup: {len(stores)} stores -> {out_dir}")
    ok = sum(backup_one(p, args.keep, args.verify, out_dir) for p in stores)
    print(f"done: {ok}/{len(stores)} backed up")
    return 0 if ok == len(stores) else 1


if __name__ == "__main__":
    sys.exit(main())
