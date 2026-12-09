#!/usr/bin/env python3
"""whiten_apparatus — PCA-whiten the apparatus granite vectors.

The apparatus cosine space is heavily anisotropic (row-pair cosines sit
in a ~0.83–0.87 band), so rank is decided by noise. Whitening (center,
renormalize, rotate by inverse-sqrt eigenvalues) spreads the space out:
on Parvas/katha_golden.json (41 anchors) cosine-only adhyaya±1 MRR@10
0.289 -> 0.344, strict hits 4 -> 8 (doc/design/search_enhancements.md §7).

What --apply does, in one writer transaction on Parvas/database/katha.duckdb:
  1. fit mu + W on all rows with embedding_granite (same recipe as the
     eval's --whiten: normalize -> center -> renormalize -> whiten,
     eigen floor 1e-6 * max, expected kept dim 383)
  2. (re)create column embedding_white FLOAT[383] and fill it
  3. write bench_data/whitening/apparatus_whitening.npz {mu, W, evals, n} atomically
Serving (master_query / sana_query apparatus legs) loads the npz,
transforms query vectors with it, and scores against embedding_white;
rows whose white vector is NULL fall back to transforming their granite
vector on the fly with the same npz. Without the npz, serving uses raw
granite — this script is purely additive over embedding_granite.

Re-run after every apparatus embed pass (the transform is corpus-wide):
  helpers/apparatus_fresh.py --embed ... && helpers/whiten_apparatus.py --apply
Take a backup before the first apply (Parvas/db-backup/).

Modes:
  --check   fit + report (dims, eigen range, white census), no writes
  --apply   fit + write column + npz (default is --check)
"""

import argparse
import sys
from pathlib import Path

import duckdb
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
KATHA_DB = ROOT / "Parvas" / "database" / "katha.duckdb"
NPZ_PATH = ROOT / "bench_data" / "whitening" / "apparatus_whitening.npz"
DIM_WHITE = 383  # eigenvalues > 1e-6*max on the current corpus; asserted at fit


def fit(V):
    """V: (n, 384) raw granite rows -> (mu, W, evals_kept, whitened_rows)."""
    Vn = V / np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-9)
    mu = Vn.mean(axis=0)
    Vc = Vn - mu
    Vc = Vc / np.maximum(np.linalg.norm(Vc, axis=1, keepdims=True), 1e-9)
    cov = (Vc.astype("float64").T @ Vc.astype("float64")) / len(Vc)
    evals, evecs = np.linalg.eigh(cov)
    keep = evals > 1e-6 * evals.max()
    if int(keep.sum()) != DIM_WHITE:
        raise SystemExit(
            f"kept dims {int(keep.sum())} != DIM_WHITE {DIM_WHITE}; "
            "update DIM_WHITE here + apparatus_fresh.py before applying")
    W = evecs[:, keep] / np.sqrt(evals[keep])
    Vw = Vc.astype("float64") @ W
    Vw = Vw / np.maximum(np.linalg.norm(Vw, axis=1, keepdims=True), 1e-9)
    return mu, W, evals[keep], Vw.astype("float32")


def load_corpus(con):
    cols = {r[1] for r in con.execute("PRAGMA table_info(apparatus)").fetchall()}
    rows = con.execute(
        "SELECT id, embedding_granite FROM apparatus "
        "WHERE embedding_granite IS NOT NULL ORDER BY id").fetchall()
    return cols, rows


def white_census(con, cols):
    if "embedding_white" not in cols:
        return "no embedding_white column yet"
    n, filled = con.execute(
        "SELECT COUNT(*), COUNT(embedding_white) FROM apparatus").fetchone()
    return f"embedding_white {filled}/{n} filled"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fit + report only (default)")
    ap.add_argument("--apply", action="store_true", help="write column + npz")
    args = ap.parse_args()
    if not KATHA_DB.exists():
        print(f"katha index missing ({KATHA_DB})", file=sys.stderr)
        return 1

    con = duckdb.connect(str(KATHA_DB), read_only=not args.apply)
    try:
        cols, rows = load_corpus(con)
        if not rows:
            print("no granite vectors to fit", file=sys.stderr)
            return 1
        ids = [r[0] for r in rows]
        V = np.vstack([np.asarray(r[1], dtype="float32") for r in rows])
        mu, W, evals, Vw = fit(V)
        print(f"corpus {len(rows)} rows; kept {len(evals)} dims; "
              f"eigen range [{evals.min():.3e}, {evals.max():.3e}]; "
              f"|mu| {float(np.linalg.norm(mu)):.3f}")
        print(white_census(con, cols))
        print(f"npz: {'present' if NPZ_PATH.exists() else 'absent'} ({NPZ_PATH})")
        if not args.apply:
            return 0

        con.execute("BEGIN TRANSACTION")
        try:
            if "embedding_white" in cols:
                con.execute("ALTER TABLE apparatus DROP COLUMN embedding_white")
            con.execute(f"ALTER TABLE apparatus ADD COLUMN embedding_white FLOAT[{DIM_WHITE}]")
            con.executemany(
                "UPDATE apparatus SET embedding_white = ? WHERE id = ?",
                [(Vw[i].tolist(), ids[i]) for i in range(len(ids))])
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        n = con.execute("SELECT COUNT(embedding_white) FROM apparatus").fetchone()[0]
        tmp = NPZ_PATH.with_suffix(".npz.tmp")
        with open(tmp, "wb") as f:
            np.savez_compressed(f, mu=mu.astype("float32"), W=W.astype("float32"),
                                evals=evals.astype("float32"), n=np.int64(len(rows)))
        tmp.replace(NPZ_PATH)
        print(f"apply: embedding_white filled {n}/{len(rows)}; wrote {NPZ_PATH}")
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
