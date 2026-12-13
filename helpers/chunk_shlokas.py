#!/usr/bin/env python3
"""Chunk-level verse embeddings (search_enhancements.md P1.2).

Whole-verse mean-pooled vectors blur verse-boundary beats: the setup and
the payoff share one vector. This splits each verse's ENGLISH text into
sentence units, packs them into chunks of <= CHUNK_MAX_WORDS words, and
embeds each chunk into `shloka_chunks(parva, adhyaya, verse, chunk_no,
text, embedding...)` in the unified store. A chunk hit maps back to its
verse (eval_golden.py --chunks, serving --chunks).

Discipline (the Sabhā lessons):
  - english-only chunks (golden queries are English; keeps beats sharp)
  - fetch/insert ORDER BY parva, adhyaya, verse
  - per-verse atomic inserts; resume-safe PER MODEL COLUMN: a verse is
    re-done for `--column C` whenever C's non-null count != expected, and
    rows are only rewritten when layout/text drifted (sibling model
    columns survive)
  - BATCH=32, retries, flushed checkpoints every 10 batches
  - bulk runs use a DEDICATED server instance (operator ruling: never
    share gemma/granite instances with findata's cache)

Usage:
  chunk_verses.py --parva 0 --port 8734 --column embedding        # bge
  chunk_verses.py --parva 2 --port 8743 --column embedding_granite
"""
import argparse
import re
import sys
import time
from pathlib import Path

import duckdb
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

BATCH = 32
REQUEST_TIMEOUT = 600  # a client timeout makes llama-server DISCARD in-flight tasks → retry recomputes the batch; generous budget (katha_fresh.py:42-48)
RETRIES = 5
CHUNK_MAX_WORDS = 30
DIMENSIONS = {
    "embedding": 1024,
    "embedding_gemma": 768,
    "embedding_gemma512": 512,
    "embedding_granite": 384,
}
SESSION = requests.Session()
SESSION.trust_env = False  # localhost servers: never route via env http_proxy
SESSION.headers.update({"Connection": "close"})

_SENT_SPLIT = re.compile(r"(?<=[.?!])\s+")


def chunk_text(english):
    """split english into sentence-packed chunks of <= CHUNK_MAX_WORDS."""
    sents = [s.strip() for s in _SENT_SPLIT.split(english or "") if s.strip()]
    chunks, cur, cur_w = [], [], 0
    for s in sents:
        w = len(s.split())
        if cur and cur_w + w > CHUNK_MAX_WORDS:
            chunks.append(" ".join(cur))
            cur, cur_w = [], 0
        cur.append(s)
        cur_w += w
    if cur:
        chunks.append(" ".join(cur))
    return chunks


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
    ap.add_argument("--parva", type=int, default=0, help="parva scope (0 = all)")
    ap.add_argument("--port", type=int, default=8734, help="embed server port")
    ap.add_argument("--column", default="embedding", choices=sorted(DIMENSIONS))
    ap.add_argument("--batch", type=int, default=BATCH)
    args = ap.parse_args()

    db_path = parva_io.SHLOKAS_DB
    if not Path(db_path).exists():
        print(f"unified verse store missing: {db_path} — run helpers/merge_verses_db.py", file=sys.stderr)
        return 2
    url = f"http://127.0.0.1:{args.port}/v1/embeddings"
    col = args.column
    dim = DIMENSIONS[col]

    con = duckdb.connect(str(db_path))
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    if "shloka_chunks" not in tables:
        extra = ", ".join(f"{c} FLOAT[{d}]" for c, d in DIMENSIONS.items())
        con.execute(
            "CREATE TABLE shloka_chunks ("
            "parva INTEGER, adhyaya INTEGER, verse INTEGER, chunk_no INTEGER, "
            f"text VARCHAR, {extra})"
        )
        print("created table shloka_chunks", flush=True)
    elif col not in {r[0] for r in con.execute("DESCRIBE shloka_chunks").fetchall()}:
        con.execute(f"ALTER TABLE shloka_chunks ADD COLUMN {col} FLOAT[{dim}]")
        print(f"created column shloka_chunks.{col}", flush=True)

    # todo = verses whose stored chunk count != recomputed expected count
    pfilter = f" WHERE parva = {int(args.parva)}" if args.parva else ""
    verses = con.execute(
        "SELECT parva, adhyaya, verse, english FROM shlokas"
        + pfilter
        + " ORDER BY parva, adhyaya, verse"
    ).fetchall()
    expected = {}
    plan = []
    for rparva, adh, v, en in verses:
        chunks = chunk_text(en)
        expected[(rparva, adh, v)] = chunks
        if chunks:
            plan.append((rparva, adh, v, chunks))
    stored_col = {
        (r[0], r[1], r[2]): r[3]
        for r in con.execute(
            f"SELECT parva, adhyaya, verse, COUNT({col}) FROM shloka_chunks"
            + pfilter
            + " GROUP BY parva, adhyaya, verse"
        ).fetchall()
    }
    stored_total = {
        (r[0], r[1], r[2]): r[3]
        for r in con.execute(
            "SELECT parva, adhyaya, verse, COUNT(*) FROM shloka_chunks"
            + pfilter
            + " GROUP BY parva, adhyaya, verse"
        ).fetchall()
    }
    stored_text = {}
    for rparva, adh, v, cno, txt in con.execute(
        "SELECT parva, adhyaya, verse, chunk_no, text FROM shloka_chunks" + pfilter
    ).fetchall():
        stored_text.setdefault((rparva, adh, v), {})[cno] = txt
    # reshaped = row layout stale (count or text drift) -> rewrite rows;
    # todo = this model's column incomplete (or layout stale) for the verse
    todo = []
    for rparva, adh, v, chunks in plan:
        key = (rparva, adh, v)
        expected_map = {i: t for i, t in enumerate(chunks)}
        reshaped = stored_total.get(key) != len(chunks) or stored_text.get(key, {}) != expected_map
        if reshaped or stored_col.get(key, 0) != len(chunks):
            todo.append((rparva, adh, v, chunks, reshaped))
    total_chunks = sum(len(c) for _, _, _, c, _ in todo)
    print(
        f"verses {len(plan)} (todo {len(todo)}, {total_chunks} chunk rows) "
        f"column={col} port={args.port}",
        flush=True,
    )
    if not todo:
        print("nothing to do — chunks complete")
        con.close()
        return 0

    total_batches = (total_chunks + args.batch - 1) // args.batch
    done_chunks = 0
    requests = 0
    chunk_texts = {(r, a, v): ch for r, a, v, ch, _ in todo}
    expected_len = {(r, a, v): len(ch) for r, a, v, ch, _ in todo}
    reshaped_by = {(r, a, v): sh for r, a, v, _c, sh in todo}
    pending = {}  # key -> {ci: vec}; written out once all chunks are back

    def write_verse(key):
        """per-verse atomic write: rewrite rows (stale layout) or just fill col."""
        rparva, adh, v = key
        vecs = pending.pop(key)
        chunks = chunk_texts[key]
        if reshaped_by[key]:
            stored_rows = con.execute(
                "SELECT COUNT(*) FROM shloka_chunks WHERE parva = ? AND adhyaya = ? AND verse = ?",
                [rparva, adh, v],
            ).fetchone()[0]
            if stored_rows:
                con.execute(
                    "DELETE FROM shloka_chunks WHERE parva = ? AND adhyaya = ? AND verse = ?",
                    [rparva, adh, v],
                )
            con.executemany(
                f"INSERT INTO shloka_chunks (parva, adhyaya, verse, chunk_no, text, {col}) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(rparva, adh, v, ci, chunks[ci], vecs[ci]) for ci in range(len(chunks))],
            )
        else:
            # row layout already correct: fill only this model's column,
            # leaving sibling model columns untouched
            con.executemany(
                f"UPDATE shloka_chunks SET {col} = ? "
                "WHERE parva = ? AND adhyaya = ? AND verse = ? AND chunk_no = ?",
                [(vecs[ci], rparva, adh, v, ci) for ci in range(len(chunks))],
            )

    buf = []  # rolling cross-verse buffer of (key, chunk_no, text)

    def embed_flush():
        nonlocal done_chunks, requests
        if not buf:
            return
        t_b = time.time()
        out = embed_batch([t for _, _, t in buf], url)
        requests += 1
        for (key, ci, _t), vec in zip(buf, out):
            pending.setdefault(key, {})[ci] = vec
        done_chunks += len(buf)
        buf.clear()
        print(f"  [{time.strftime('%H:%M:%S')}] batch {requests}/{total_batches} "
              f"done in {time.time() - t_b:.1f}s", flush=True)
        for key in list(pending):
            if len(pending[key]) == expected_len[key]:
                write_verse(key)
        if requests % 10 == 0:
            con.execute("CHECKPOINT")
            print(f"  checkpoint {done_chunks}/{total_chunks} chunks", flush=True)

    t_run = time.time()
    print(f"  [{time.strftime('%H:%M:%S')}] embed start: {total_chunks} chunks "
          f"({total_batches} batches)", flush=True)
    for rparva, adh, v, chunks, _sh in todo:
        for ci, t in enumerate(chunks):
            buf.append(((rparva, adh, v), ci, t))
            if len(buf) >= args.batch:
                embed_flush()
    embed_flush()
    print(f"  [{time.strftime('%H:%M:%S')}] embed end in {time.time() - t_run:.1f}s",
          flush=True)
    for key in list(pending):  # straddlers from the last partial buffer
        write_verse(key)
    con.execute("CHECKPOINT")
    done = con.execute(f"SELECT COUNT(*) FROM shloka_chunks WHERE {col} IS NOT NULL").fetchone()[0]
    total_rows = con.execute("SELECT COUNT(*) FROM shloka_chunks").fetchone()[0]
    print(f"done: {done}/{total_rows} chunk rows embedded ({col})", flush=True)
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
