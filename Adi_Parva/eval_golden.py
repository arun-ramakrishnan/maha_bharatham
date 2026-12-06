#!/usr/bin/env python3
"""Golden retrieval evaluation for a parva's verse index.

Queries are semantic (English/Sanskrit, conceptual) with expected anchor
verses. We compute top-10 retrieval and report whether any expected verse
appears, plus mean reciprocal rank.

Backend: served bge-m3 Q8_0 (:8734) — same as embed/query.

Usage:
  python3 eval_golden.py [--parva N] [--golden path]
"""
import argparse
import json
import sys
from pathlib import Path

import duckdb
import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "helpers"))
import parva_io  # noqa: E402

HTTP_URL = "http://127.0.0.1:8734/v1/embeddings"


def embed(text):
    r = requests.post(HTTP_URL, json={"input": [text]}, timeout=60)
    r.raise_for_status()
    return np.array(r.json()["data"][0]["embedding"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=1)
    ap.add_argument("--golden", type=Path, default=None)
    args = ap.parse_args()

    try:
        short, parva_dir, db_path = parva_io.parva_info(args.parva)
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)

    db = duckdb.connect(str(db_path))
    golden_path = args.golden or (parva_dir / "golden_queries.json")
    n = db.execute("SELECT COUNT(*) FROM verses WHERE embedding IS NOT NULL").fetchone()[0]
    print(f"indexed verses: {n}\n")

    scores = []
    GOLDEN_QUERIES = json.loads(golden_path.read_text(encoding="utf-8"))
    for g in GOLDEN_QUERIES:
        vec = embed(g["query"]).tolist()
        rows = db.execute(
            """
            SELECT adhyaya, verse FROM verses
            WHERE embedding IS NOT NULL
            ORDER BY list_cosine_similarity(CAST(embedding AS FLOAT[]), ?) DESC
            LIMIT 10
            """,
            [vec],
        ).fetchall()
        keys = [(a, v) for a, v in rows]
        # golden entries are [parva, adhyaya, verse] triples; actual keys
        # are (adhyaya, verse) — drop the leading parva element.
        expected = [(e[1], e[2]) for e in g["expected"]]
        hit = any(ek in keys for ek in expected)
        rank = next((i + 1 for i, k in enumerate(keys) if k in expected), None)
        mrr = 1.0 / rank if rank else 0.0
        scores.append(mrr)
        print(f"{'HIT ' if hit else 'MISS'} {g['query'][:60]}")
        print(f"    expected {expected} | top1 {keys[0]} | rank {rank}")
        if not hit:
            print(f"    top10: {keys}")

    print(f"\nMRR@10 = {np.mean(scores):.3f}  ({sum(1 for s in scores if s>0)}/{len(scores)} queries hit)")
    db.close()


if __name__ == "__main__":
    main()
