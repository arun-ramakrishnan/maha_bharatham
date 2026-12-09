#!/usr/bin/env python3
"""db_maint — VACUUM/ANALYZE + dead-block census for the sanathanam stores.

Findata model (helpers/maintenance/store_sweep.py + db_maint.py +
duckdb_block_anatomy.py), scaled to this repo's three active stores in
Parvas/database/: per store, census block anatomy (live vs dead blocks
via PRAGMA database_size + PRAGMA storage_info union), then
CHECKPOINT + VACUUM + ANALYZE + CHECKPOINT, then re-census and report
what was reclaimed. Stores a writer holds (running rebuild/embed) are
skipped with a note — maintenance never blocks on, or kills, a writer.

DuckDB honesty note (findata measurement, store_sweep.py): VACUUM
rewrites table data but freed blocks are not always returned to the
file — the anatomy census, not the file size, is the waste metric.
A store still above the warn threshold AFTER vacuum needs a swap
rebuild (export/reimport via the leg's own --apply), not more vacuums.

Warn thresholds (scaled to <=250 MB stores; findata's are 2 GB/60%):
dead >= 20 MB AND >= 10% of file. Post-maint breach exits 1.

Usage:
  python3 helpers/db_maint.py            # census + vacuum/analyze + re-census
  python3 helpers/db_maint.py --check    # read-only census only, no mutation
  python3 helpers/db_maint.py STORE...   # named stores only

Makefile: `make maint` (this + snapshot), `make maint-check` (census only).
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WARN_DEAD_BYTES = 20_000_000
WARN_DEAD_PCT = 10.0


def discover_stores():
    hits = sorted(set(ROOT.glob("Parvas/database/*.duckdb"))
                  | set(ROOT.glob("Parvas/*.duckdb")))
    return [p for p in hits if "legacy" not in p.parts]


def anatomy(con, path: Path) -> dict:
    """Live vs dead blocks over an open connection (findata formula)."""
    _n, _s, block_size, total_blocks, blocks_used, *_r = con.execute(
        "PRAGMA database_size").fetchone()
    live: set[int] = set()
    tables = con.execute(
        "SELECT schema_name, table_name FROM duckdb_tables() "
        "WHERE NOT internal ORDER BY schema_name, table_name"
    ).fetchall()
    for schema, table in tables:
        q = table if schema == "main" else f"{schema}.{table}"
        rows = con.execute(f"PRAGMA storage_info('{q}')").fetchall()
        cols = [c[0] for c in con.description]
        bi, abi = cols.index("block_id"), cols.index("additional_block_ids")
        for row in rows:
            if row[bi] is not None:
                live.add(row[bi])
            for extra in row[abi] or ():
                live.add(extra)
    dead = max(blocks_used - len(live), 0)
    fs = path.stat().st_size
    return {
        "file_bytes": fs,
        "block_size": block_size,
        "total_blocks": total_blocks,
        "blocks_used": blocks_used,
        "live_blocks": len(live),
        "dead_blocks": dead,
        "dead_bytes": dead * block_size,
        "dead_pct": round(dead * block_size * 100.0 / fs, 1) if fs else 0.0,
    }


def over_warn(a: dict) -> bool:
    return (a["dead_bytes"] >= WARN_DEAD_BYTES
            and a["dead_pct"] >= WARN_DEAD_PCT)


def render(a: dict) -> str:
    return (f"{a['file_bytes'] / 1e6:.1f} MB, {a['blocks_used']} blocks used, "
            f"live {a['live_blocks']}, dead {a['dead_bytes'] / 1e6:.1f} MB "
            f"({a['dead_pct']}%)")


def maintain_one(path: Path, check_only: bool) -> bool:
    """Returns True when the store ends healthy (or was skipped-locked)."""
    import duckdb

    try:
        con = duckdb.connect(str(path), read_only=check_only)
    except duckdb.IOException as e:
        print(f"  SKIP {path.name}: writer holds it ({e})", flush=True)
        return True
    try:
        before = anatomy(con, path)
        print(f"  {path.name}: before: {render(before)}", flush=True)
        if over_warn(before):
            print(f"  WARN {path.name}: dead {before['dead_bytes'] / 1e6:.1f} MB "
                  f"({before['dead_pct']}%) above threshold "
                  f"({WARN_DEAD_BYTES / 1e6:.0f} MB / {WARN_DEAD_PCT}%)", flush=True)
        if check_only:
            return not over_warn(before)
        con.execute("CHECKPOINT")
        con.execute("VACUUM")
        con.execute("ANALYZE")
        con.execute("CHECKPOINT")
        after = anatomy(con, path)
        reclaimed = before["file_bytes"] - after["file_bytes"]
        print(f"  {path.name}: after:  {render(after)} "
              f"(file {'+' if reclaimed < 0 else ''}{reclaimed / 1e6:.1f} MB)", flush=True)
        if over_warn(after):
            print(f"  WARN {path.name}: still dead {after['dead_bytes'] / 1e6:.1f} MB "
                  f"({after['dead_pct']}%) after VACUUM — swap-rebuild this store "
                  f"(its leg's --apply) to compact", flush=True)
            return False
        return True
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true",
                    help="read-only census only (no CHECKPOINT/VACUUM/ANALYZE)")
    ap.add_argument("stores", nargs="*", help="named stores (default: all)")
    args = ap.parse_args()
    stores = discover_stores()
    if args.stores:
        wanted = set(args.stores)
        stores = [p for p in stores if p.name in wanted or p.stem in wanted]
    if not stores:
        sys.exit("no active stores found under Parvas/database/")
    print(f"db_maint: {len(stores)} store(s){' [check-only]' if args.check else ''}")
    ok = all(maintain_one(p, args.check) for p in stores)
    print(f"done: {'healthy' if ok else 'WARN — dead space above threshold (see lines above)'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
