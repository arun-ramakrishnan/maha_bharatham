#!/usr/bin/env python3
"""Embed verse rows with served bge-m3 Q8_0 (llama-server :8734) and store
vectors in duckdb.

Embedding text = English + Sanskrit (when attached). Vectors are stored
as FLOAT[1024] in `verses.embedding`; retrieval uses duckdb
list_cosine_similarity.

Usage:
  python3 embed_verses.py [--parva N]
"""
import argparse
import sys
from pathlib import Path

import duckdb
import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "helpers"))
import parva_io  # noqa: E402

BATCH = 64
HTTP_PORT = 8734
HTTP_URL = f"http://127.0.0.1:{HTTP_PORT}/v1/embeddings"


def embed_texts(texts):
    """Return np.ndarray (n, 1024) in batch chunks via the served leg."""
    outs = []
    for i in range(0, len(texts), BATCH):
        chunk = texts[i : i + BATCH]
        r = requests.post(HTTP_URL, json={"input": chunk}, timeout=120)
        r.raise_for_status()
        data = r.json()["data"]
        outs.append(np.array([d["embedding"] for d in data]))
    return np.vstack(outs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=1)
    args = ap.parse_args()

    try:
        short, parva_dir, db_path = parva_io.parva_info(args.parva)
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)

    print(f"backend: http (bge-m3 Q8_0 @ {HTTP_URL}) parva={args.parva} ({short})")
    db = duckdb.connect(str(db_path))
    db.execute("ALTER TABLE verses ADD COLUMN IF NOT EXISTS embedding FLOAT[]")
    rows = db.execute(
        "SELECT rowid, english, sanskrit FROM verses WHERE embedding IS NULL"
    ).fetchall()
    print(f"embedding {len(rows)} rows")
    texts = []
    for _rid, en, sk in rows:
        parts = [en] if en else []
        if sk:
            parts.append(sk)
        texts.append(" [SEP] ".join(parts))
    vecs = embed_texts(texts)
    # duckdb autocommits each executemany → each 10K batch is its own
    # transaction; no explicit COMMIT needed (and it errors when no
    # transaction is active).
    CP = 10000
    for i in range(0, len(rows), CP):
        end = min(i + CP, len(rows))
        db.executemany(
            "UPDATE verses SET embedding = ? WHERE rowid = ?",
            [(vecs[j].tolist(), rows[j][0]) for j in range(i, end)],
        )
        print(f"  checkpoint {end}/{len(rows)}")
    done = db.execute("SELECT COUNT(*) FROM verses WHERE embedding IS NOT NULL").fetchone()[0]
    print(f"embedded {done}/{len(rows)}")
    db.close()


if __name__ == "__main__":
    main()
