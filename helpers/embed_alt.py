#!/usr/bin/env python3
"""embed-alt: embed a parva into an alternate model column (A/B trials).

Writes into a side column (e.g. `embedding_gemma`), leaving the primary
bge-m3 `embedding` column untouched (unless --column embedding, the
unified primary fill). Same streaming discipline as embed_verses.py:
fetch ORDER BY parva, adhyaya, verse (the Sabhā rowid lesson), embed in
batches, write each batch's rows to the store immediately (streaming
checkpoints; a kill mid-run resumes via the IS NULL filter), retries.
Column must be created first (created here if absent).

Usage:
  embed_alt.py --parva 2 --port 8732 --column embedding_gemma
  embed_alt.py --unified --parva 1 --port 8742 --column embedding_gemma  # unified store fill
"""
import argparse
import sys
import time
from pathlib import Path

import duckdb
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "helpers"))
import embed_cache as ec
import parva_io

# Benchmark 2026-12-13 (192-text mixed shloka+katha corpus, :8734): client
# batch size and concurrency are NOT the bottleneck (32/64/128, 1-2 conns all
# land in 210-270s; wall variance dominates small flag changes) — bge-m3 Q8
# on 4 CPU cores is compute-bound at ~0.7-0.9 texts/s.  What DOES matter is
# not discarding work: a client timeout makes llama-server drop its in-flight
# tasks, so a retry recomputes the whole batch (katha_fresh.py:42-48 wedge).
# 128-text batches keep the POST count (and cache checkpoints) low while the
# 600s budget covers even a 128 x ~800-token section batch on this box.
BATCH = 128
REQUEST_TIMEOUT = 600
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
    texts = [((c[3] or "") + "\n" + (c[4] or "")).strip() for c in rows]
    # content-hash cache: identical texts (duplicate chunks, reverted fixes,
    # repeat runs) never re-embed; the model label keeps vector spaces apart.
    model = ec.model_label(args.column)
    cache = ec.connect()
    shas = [ec.text_sha(t) for t in texts]
    have = ec.lookup(cache, set(shas), model)
    uniq = {}
    for t, s in zip(texts, shas):
        if s not in have:
            uniq.setdefault(s, t)
    todo = list(uniq.items())
    n_batches = (len(todo) + BATCH - 1) // BATCH
    print(f"{short}: {total} rows via :{args.port} -> {args.column}: "
          f"{total - sum(1 for s in shas if s not in uniq)} texts cached, "
          f"{len(todo)} to embed ({n_batches} batches)", flush=True)

    # sha -> row indices, so each embed batch can write its rows straight to
    # the store (streaming checkpoints, like embed_verses.py): a kill/lock-
    # refusal mid-run leaves the DB partially filled and resumable via the
    # `IS NULL` filter above, instead of all-or-nothing at the end.
    sha_rows = {}
    for idx, s in enumerate(shas):
        sha_rows.setdefault(s, []).append(idx)
    written = 0

    def write_rows(idxs):
        nonlocal written
        if not idxs:
            return
        con.executemany(
            f"UPDATE {tbl} SET {args.column} = ? WHERE parva = ? AND adhyaya = ? AND verse = ?",
            [(have[shas[i]], rows[i][0], rows[i][1], rows[i][2]) for i in idxs],
        )
        written += len(idxs)

    t_run = time.time()
    print(f"  [{time.strftime('%H:%M:%S')}] embed start: {len(todo)} texts "
          f"({n_batches} batches), {total} rows", flush=True)
    for i in range(0, len(rows), BATCH):
        idxs = list(range(i, min(i + BATCH, len(rows))))
        todo_chunk = [(shas[k], texts[k]) for k in idxs if shas[k] not in have]
        # embed only the not-yet-cached unique texts of this row-window
        seen = {}
        for s, t in todo_chunk:
            seen.setdefault(s, t)
        if seen:
            vecs = embed_batch(list(seen.values()), url)
            fresh = [(s, v) for s, v in zip(seen.keys(), vecs)]
            ec.store(cache, fresh, model,
                     source=f"{'shloka' if tbl == 'shlokas' else 'chunks'}:"
                            f"{args.column.removeprefix('embedding') or 'bge'}")
            have.update(fresh)
        write_rows(idxs)
        done_txt = min(i + BATCH, len(rows))
        print(f"  [{time.strftime('%H:%M:%S')}] rows {i + 1}-{done_txt}/{total} "
              f"written ({written} total)", flush=True)
        if (i // BATCH + 1) % 10 == 0 or i + BATCH >= len(rows):
            cache.execute("CHECKPOINT")
            con.execute("CHECKPOINT")
            print(f"  checkpoint rows {done_txt}/{total}", flush=True)
    print(f"  [{time.strftime('%H:%M:%S')}] embed end in {time.time() - t_run:.1f}s",
          flush=True)
    missing = [rows[i] for i, s in enumerate(shas) if s not in have]
    if missing:
        print(f"WARNING: {len(missing)} rows still have no vector "
              f"(first: parva={missing[0][0]} {missing[0][1]}.{missing[0][2]})", flush=True)
    cache.close()
    con.execute("CHECKPOINT")
    done = con.execute(f"SELECT COUNT(*) FROM {tbl} WHERE {args.column} IS NOT NULL").fetchone()[0]
    print(f"done: {done} rows with {args.column} ({short})", flush=True)
    con.close()


if __name__ == "__main__":
    main()
