#!/usr/bin/env python3
"""Derive gemma@512 side column from stored 768-d gemma vectors.

Matryoshka truncation recipe (findata helpers/core/gemma_embedder.py):
  vec512 = vec768[:512]; vec512 /= ||vec512||
Writes `embedding_gemma512` FLOAT[512] into the parva's verses table.
Idempotent: reruns overwrite the column. Safe to run while other
processes embed different columns on the same DB (single-writer).

Usage:
  python3 helpers/derive_gemma512.py --parva 2
"""
import argparse
import sys
from pathlib import Path

import duckdb
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "helpers"))
import parva_io  # noqa: E402

MRL = 512
SRC = "embedding_gemma"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=1)
    args = ap.parse_args()
    _short, _pdir, db_path = parva_io.parva_info(args.parva)

    con = duckdb.connect(str(db_path))
    cols = {r[0] for r in con.execute("DESCRIBE verses").fetchall()}
    dst = "embedding_gemma512"
    if dst not in cols:
        con.execute(f"ALTER TABLE verses ADD COLUMN {dst} FLOAT[{MRL}]")
    rows = con.execute(
        f"SELECT adhyaya, verse, {SRC} FROM verses WHERE {SRC} IS NOT NULL"
    ).fetchall()
    total = len(rows)
    print(f"deriving {dst} from {SRC} for {total} rows", flush=True)
    step = 1000
    for i in range(0, total, step):
        chunk = rows[i : i + step]
        upserts = []
        for a, v_no, src in chunk:
            v = np.asarray(src, dtype="float32")[:MRL]
            norm = float(np.linalg.norm(v))
            if norm > 0:
                v = v / norm
            upserts.append((v.tolist(), a, v_no))
        con.executemany(
            f"UPDATE verses SET {dst} = ? WHERE adhyaya = ? AND verse = ?",
            upserts,
        )
        con.execute("CHECKPOINT")
        print(f"  checkpoint {min(i + step, total)}/{total}", flush=True)
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
