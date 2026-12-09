#!/usr/bin/env python3
"""One-time merge: per-parva verse DBs -> unified Parvas/database/shlokas.duckdb.

The per-parva split (adi.duckdb, sabha.duckdb) predates the unified
katha/doc indexes and drifted (Adi lacks the side embed columns). The
embed servers serialize compute anyway, so per-parva files bought no
write parallelism — only schema drift and query fragmentation.

Builds shlokas(parva, adhyaya, verse, ...) as the UNION of every
registered parva DB, embedding columns aligned by name (missing -> NULL).
Source DBs attach read-only and are left untouched (frozen inputs).
Idempotent: rebuilds the output from scratch each run.

Usage: python3 helpers/merge_verses_db.py
"""
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402

OUT_DB = parva_io.PARVAS / "database" / "shlokas.duckdb"
# embed columns in canonical order (missing in a source -> NULL)
EMBED_COLS = ["embedding", "embedding_gemma", "embedding_gemma512", "embedding_granite"]
CORE_COLS = ["adhyaya", "verse", "verse_end", "english", "sanskrit", "bori_ce", "page"]


def main():
    sources = []
    for p in parva_io.PARVA_MAP:
        short, _dir, db_path = parva_io.parva_info(p)
        if not Path(db_path).exists():
            print(f"skip parva {p} ({short}): no {db_path}")
            continue
        sources.append((p, short, db_path))
    if not sources:
        print("no source parva DBs found")
        return 1

    # union schema: every column seen in any source
    schemas = {}
    for p, short, db_path in sources:
        con = duckdb.connect(str(db_path), read_only=True)
        schemas[p] = [(r[0], r[1]) for r in con.execute("DESCRIBE verses").fetchall()]
        con.close()
    all_cols = list(dict.fromkeys(c for cols in schemas.values() for c, _ in cols))
    # "parva" is prepended explicitly (sources that already carry one are
    # folded into it)
    ordered = ([c for c in CORE_COLS if c in all_cols and c != "parva"]
               + [c for c in EMBED_COLS if c in all_cols]
               + [c for c in all_cols if c not in CORE_COLS and c not in EMBED_COLS and c != "parva"])
    # column types: first non-VARCHAR declaration wins — embed columns
    # absent from one source's schema must stay FLOAT[n], not VARCHAR
    col_types = {}
    for cols in schemas.values():
        for c, t in cols:
            if c not in col_types or (col_types[c] == "VARCHAR" and t != "VARCHAR"):
                col_types[c] = t

    out = duckdb.connect(str(OUT_DB))
    out.execute("DROP TABLE IF EXISTS verses")
    col_defs = ", ".join(f"{c} {col_types.get(c, 'VARCHAR')}" for c in ordered)
    out.execute(f"CREATE TABLE shlokas (parva INTEGER, {col_defs})")
    insert_cols = ["parva"] + ordered
    for p, short, db_path in sources:
        src_cols = [c for c, _ in schemas[p]]
        sel = ", ".join(
            f"{c}" if c in src_cols else "NULL" for c in ordered
        )
        con = duckdb.connect(str(db_path), read_only=True)
        n = con.execute(f"SELECT COUNT(*) FROM ({'SELECT ' + sel + ' FROM verses'})").fetchone()[0]
        rows = con.execute(f"SELECT {p}, {sel} FROM verses").fetchall()
        con.close()
        placeholders = ", ".join("?" for _ in insert_cols)
        out.executemany(
            f"INSERT INTO shlokas ({', '.join(insert_cols)}) VALUES ({placeholders})",
            rows,
        )
        print(f"parva {p} ({short}): {n} rows merged")
    out.execute("CHECKPOINT")

    # verify: per-parva counts + per-column non-null against sources
    print("\nverification (unified vs source):")
    ok = True
    for p, short, db_path in sources:
        u = out.execute(f"SELECT COUNT(*) FROM shlokas WHERE parva = {p}").fetchone()[0]
        con = duckdb.connect(str(db_path), read_only=True)
        s = con.execute("SELECT COUNT(*) FROM verses").fetchone()[0]
        con.close()
        flag = "ok" if u == s else "MISMATCH"
        ok = ok and u == s
        print(f"  parva {p}: unified {u} vs source {s} {flag}")
        for c in (c for c in ordered if c in ("embedding", "embedding_gemma", "embedding_gemma512", "embedding_granite")):
            if c not in schemas[p]:
                continue
            un = out.execute(
                f"SELECT COUNT(*) FROM shlokas WHERE parva = {p} AND {c} IS NOT NULL"
            ).fetchone()[0]
            con = duckdb.connect(str(db_path), read_only=True)
            sn = con.execute(f"SELECT COUNT(*) FROM verses WHERE {c} IS NOT NULL").fetchone()[0]
            dims_u = out.execute(
                f"SELECT len({c}) FROM shlokas WHERE parva = {p} AND {c} IS NOT NULL LIMIT 1"
            ).fetchone()
            dims_s = con.execute(
                f"SELECT len({c}) FROM verses WHERE {c} IS NOT NULL LIMIT 1"
            ).fetchone()
            con.close()
            good = un == sn and dims_u == dims_s
            ok = ok and good
            print(f"    {c}: {un} vs {sn} dims {dims_u[0] if dims_u else '-'} vs "
                  f"{dims_s[0] if dims_s else '-'} {'ok' if good else 'MISMATCH'}")
    total = out.execute("SELECT COUNT(*) FROM shlokas").fetchone()[0]
    print(f"\ntotal: {total} verses in {OUT_DB}")
    out.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
