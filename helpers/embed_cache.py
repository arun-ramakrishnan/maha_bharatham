#!/usr/bin/env python3
"""embed-cache: shared content-hash embedding cache for katha + shloka builds.

Same doctrine as findata's helpers/core/embed_cache.py: the key is
(sha256(text), model label) and never the population.  A text edit misses
and re-embeds only that text; a model swap re-embeds everything (the label
is part of the key, so vectors of different spaces are never served for
each other).  The cache is DERIVED state in its own sidecar DuckDB
(Parvas/database/embed_cache.duckdb) so neither the katha index nor the
shloka store carries it as a fact.

Best-effort: callers degrade to uncached embedding when the cache cannot
open.  Writers are maintenance paths (serialized by the fresh discipline);
readers open the file read-only.
"""
import hashlib
import time
from pathlib import Path

import duckdb

CACHE_DB = Path(__file__).resolve().parents[1] / "Parvas" / "database" / "embed_cache.duckdb"

# Vector-space label per target column: vectors from different models must
# never be served for each other's spaces.
MODEL_BY_COLUMN = {
    "embedding": "bge-m3-q8",
    "embedding_gemma": "embeddinggemma-2-q8",
    "embedding_gemma512": "embeddinggemma-2-q8@512",
    "embedding_granite": "granite-embedding-97m-r2",
}


def model_label(column="embedding"):
    return MODEL_BY_COLUMN.get(column, f"col:{column}")


def text_sha(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def connect(path=None, read_only=False):
    """Cache connection; writers ensure the table exists."""
    con = duckdb.connect(str(path or CACHE_DB), read_only=read_only)
    if not read_only:
        con.execute(
            """CREATE TABLE IF NOT EXISTS embed_cache (
                text_sha VARCHAR,
                model VARCHAR,
                embedding FLOAT[],
                created TIMESTAMP DEFAULT current_timestamp,
                PRIMARY KEY (text_sha, model)
            )"""
        )
        # cohort stamp (analytics only, never a lookup key — findata
        # doctrine); legacy cache files gain it on first writer open
        cols = {r[0] for r in con.execute("DESCRIBE embed_cache").fetchall()}
        if "source" not in cols:
            con.execute("ALTER TABLE embed_cache ADD COLUMN source VARCHAR")
    return con


def lookup(con, shas, model):
    """sha → vector for the shas already cached (chunked IN lists)."""
    out = {}
    shas = list(shas)
    for i in range(0, len(shas), 500):
        chunk = shas[i : i + 500]
        ph = ",".join("?" * len(chunk))
        for sha, vec in con.execute(
            f"SELECT text_sha, embedding FROM embed_cache "
            f"WHERE model = ? AND text_sha IN ({ph})",
            [model, *chunk],
        ).fetchall():
            out[sha] = vec
    return out


def store(con, items, model, source=None):
    """Upsert (sha, vector) pairs for one model label (+ cohort stamp)."""
    items = list(items)
    if items:
        con.executemany(
            "INSERT OR REPLACE INTO embed_cache (text_sha, model, embedding, source) "
            "VALUES (?, ?, ?, ?)",
            [(s, model, v, source) for s, v in items],
        )


def bench(items, label):
    """Tag line for embed loops so mixed rebuild logs stay greppable."""
    print(f"[{label}] {items} items", flush=True)


def timeit(label):
    """Duration in seconds for a labelled phase (``to embed`` batches)."""
    t0 = time.monotonic()
    return lambda: f"[{label}] {time.monotonic() - t0:.1f}s"
