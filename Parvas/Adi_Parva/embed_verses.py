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
import time
from pathlib import Path

import duckdb
import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "helpers"))
import parva_io  # noqa: E402

BATCH = 32  # server throughput ≈0.5s/text → 32-text batch ≈17s (safe under timeout)
HTTP_PORT = 8734
HTTP_URL = f"http://127.0.0.1:{HTTP_PORT}/v1/embeddings"

SESSION = requests.Session()  # reuse connections; avoid keep-alive deadlock
SESSION.headers.update({"Connection": "close"})
RETRIES = 5
REQUEST_TIMEOUT = 60  # seconds: headroom above measured 17s/32-text batch


def embed_texts(texts, batch_no=None, nbatches=None):
    """Return np.ndarray (n, 1024) in batch chunks via the served leg.

    Logs every completed batch (flushed) so progress is visible in real
    time; retries with backoff on per-request failure. `batch_no`/
    `nbatches` are the GLOBAL batch position/total (this function is
    called once per batch, so a local count is always 1/1).
    """
    outs = []
    label = ""
    if batch_no is not None and nbatches is not None:
        label = f" {batch_no}/{nbatches}"
    for i in range(0, len(texts), BATCH):
        chunk = texts[i : i + BATCH]
        t_b = time.time()
        last_err = None
        for attempt in range(RETRIES):
            try:
                r = SESSION.post(
                    HTTP_URL, json={"input": chunk}, timeout=REQUEST_TIMEOUT
                )
                r.raise_for_status()
                data = r.json()["data"]
                break
            except (requests.RequestException, ValueError, KeyError) as e:
                last_err = e
                if attempt == RETRIES - 1:
                    raise
                print(
                    f"  retry {attempt + 1}/{RETRIES} for batch{label} ({e})",
                    flush=True,
                )
        else:
            raise RuntimeError(f"embed retries exhausted: {last_err}")
        outs.append(np.array([d["embedding"] for d in data]))
        print(f"  [{time.strftime('%H:%M:%S')}] batch{label} done "
              f"in {time.time() - t_b:.1f}s", flush=True)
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
        "SELECT adhyaya, verse, english, sanskrit FROM verses WHERE embedding IS NULL ORDER BY adhyaya, verse"
    ).fetchall()
    print(f"embedding {len(rows)} rows")
    texts = []
    for _a, _v, en, sk in rows:
        parts = [en] if en else []
        if sk:
            parts.append(sk)
        texts.append(" [SEP] ".join(parts))
    # Streaming checkpoints: embed one batch, write it immediately. Partial
    # progress persists and is visible (duckdb autocommits each
    # executemany); a kill mid-run only loses the in-flight batch, and a
    # re-run resumes via `WHERE embedding IS NULL`.
    CP = 10000
    nbatches = (len(rows) + BATCH - 1) // BATCH
    t_run = time.time()
    print(f"  [{time.strftime('%H:%M:%S')}] embed start: {len(rows)} rows "
          f"({nbatches} batches)", flush=True)
    for i in range(0, len(rows), BATCH):
        j = min(i + BATCH, len(rows))
        vecs = embed_texts(texts[i:j], i // BATCH + 1, nbatches)
        db.executemany(
            "UPDATE verses SET embedding = ? WHERE adhyaya = ? AND verse = ?",
            [(vecs[k].tolist(), rows[i + k][0], rows[i + k][1]) for k in range(len(vecs))],
        )
        if (j // CP) != (i // CP) or j == len(rows):
            print(f"  [{time.strftime('%H:%M:%S')}] checkpoint {j}/{len(rows)}", flush=True)
    print(f"  [{time.strftime('%H:%M:%S')}] embed end in {time.time() - t_run:.1f}s",
          flush=True)
    done = db.execute("SELECT COUNT(*) FROM verses WHERE embedding IS NOT NULL").fetchone()[0]
    print(f"embedded {done}/{len(rows)}")
    db.close()


if __name__ == "__main__":
    main()
