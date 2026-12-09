#!/usr/bin/env python3
"""embed-alt: embed a parva into an alternate model column (A/B trials).

Writes into a side column (e.g. `embedding_gemma`), leaving the primary
bge-m3 `embedding` column untouched. Same streaming/discipline as
embed_verses.py: fetch ORDER BY adhyaya, verse (the Sabhā rowid lesson),
batches of 32, retries, flushed checkpoints. Column must be created first.

Usage:
  embed_alt.py --parva 2 --port 8732 --column embedding_gemma
  embed_alt.py --unified --parva 1 --port 8742 --column embedding_gemma  # unified store fill
"""
import argparse
import sys
from pathlib import Path

import duckdb
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "helpers"))
import parva_io  # noqa: E402

BATCH = 32
REQUEST_TIMEOUT = 60
RETRIES = 5
SESSION = requests.Session()
SESSION.trust_env = False  # localhost servers: never route via env http_proxy
SESSION.headers.update({"Connection": "close"})
DIMS = {"embedding": 1024, "embedding_gemma": 768, "embedding_gemma512": 512, "embedding_granite": 384}


def embed_batch(texts, url):
    last_err = None
    for attempt in range(RETRIES):
        try:
            r = SESSION.post(url, json={"input": texts}, timeout=REQUEST_TIMEOUT)
            r.raise_for_status()
            return [d["embedding"] for d in r.json()["data"]]
        except (requests.RequestException, ValueError, KeyError) as e:
            last_err = e
            if attempt == RETRIES - 1:
                raise RuntimeError(f"embed retries exhausted: {last_err}")
            import time

            time.sleep(2 * (attempt + 1))  # 503 while model loads / slots busy
            print(f"  retry {attempt + 1}/{RETRIES} ({e})", flush=True)
    raise RuntimeError(f"embed failed: {last_err}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=1)
    ap.add_argument("--port", type=int, default=8732)
    ap.add_argument("--column", default="embedding_gemma")
    ap.add_argument("--unified", action="store_true",
                    help="fill Parvas/database/shlokas.duckdb instead of the per-parva db")
    args = ap.parse_args()

    if args.unified:
        short = f"shlokas.duckdb[parva={args.parva}]"
        db_path = parva_io.SHLOKAS_DB
        parva_where = f" AND parva = {int(args.parva)}" if args.parva else ""
    else:
        short, _pdir, db_path = parva_io.parva_info(args.parva)
        parva_where = ""
    url = f"http://127.0.0.1:{args.port}/v1/embeddings"
    tbl = "shlokas" if args.unified else "verses"

    con = duckdb.connect(str(db_path))
    # ensure side column
    cols = {r[0] for r in con.execute(f"DESCRIBE {tbl}").fetchall()}
    if args.column not in cols:
        con.execute(f"ALTER TABLE {tbl} ADD COLUMN {args.column} FLOAT[{DIMS.get(args.column, 768)}]")
        print(f"created column {tbl}.{args.column}", flush=True)

    rows = con.execute(
        f"SELECT parva, adhyaya, verse, english, sanskrit FROM {tbl} "
        f"WHERE {args.column} IS NULL{parva_where} ORDER BY parva, adhyaya, verse"
    ).fetchall()
    total = len(rows)
    n_batches = (total + BATCH - 1) // BATCH
    print(f"{short}: embedding {total} rows via :{args.port} -> {args.column} ({n_batches} batches)", flush=True)

    for i in range(0, total, BATCH):
        chunk = rows[i : i + BATCH]
        texts = [((c[3] or "") + "\n" + (c[4] or "")).strip() for c in chunk]
        vecs = embed_batch(texts, url)
        con.executemany(
            f"UPDATE {tbl} SET {args.column} = ? WHERE parva = ? AND adhyaya = ? AND verse = ?",
            [(vecs[k], chunk[k][0], chunk[k][1], chunk[k][2]) for k in range(len(chunk))],
        )
        print(f"  batch {i // BATCH + 1}/{n_batches} done", flush=True)
        if (i // BATCH + 1) % 10 == 0 or i + BATCH >= total:
            con.execute("CHECKPOINT")
            print(f"  checkpoint {i + BATCH}/{total}", flush=True)

    con.execute("CHECKPOINT")
    done = con.execute(f"SELECT COUNT(*) FROM {tbl} WHERE {args.column} IS NOT NULL").fetchone()[0]
    print(f"done: {done}/{total} embedded ({short}.{args.column})", flush=True)
    con.close()


if __name__ == "__main__":
    main()
