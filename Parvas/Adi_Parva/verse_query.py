#!/usr/bin/env python3
"""Semantic verse retrieval over adi.duckdb via duckdb cosine similarity."""
import sys
from pathlib import Path

import duckdb
import numpy as np
import requests

ROOT = Path("/home/arun/Research/sanathanam/Parvas/Adi_Parva")
DB = ROOT / "adi.duckdb"
HTTP_URL = "http://127.0.0.1:8734/v1/embeddings"


def embed(text):
    r = requests.post(HTTP_URL, json={"input": [text]}, timeout=60)
    r.raise_for_status()
    return np.array(r.json()["data"][0]["embedding"])


def main():
    q = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "kings who conquered the earth through dharma"
    k = 8
    vec = embed(q).tolist()
    db = duckdb.connect(str(DB))
    rows = db.execute(
        """
        SELECT adhyaya, verse, verse_end, english, sanskrit,
               list_cosine_similarity(CAST(embedding AS FLOAT[]), ?) AS sim
        FROM verses
        WHERE embedding IS NOT NULL
        ORDER BY sim DESC
        LIMIT ?
        """,
        [vec, k],
    ).fetchall()
    print(f"query: {q}\n")
    for adh, v, vend, en, sk, sim in rows:
        print(f"[1.{adh}.{v}] sim={sim:.3f}")
        if en:
            print("  EN:", " ".join(en.split())[:220])
        if sk:
            print("  SK:", sk[:120])
        print()

    db.close()


if __name__ == "__main__":
    main()
