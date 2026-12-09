#!/usr/bin/env python3
"""doc-query: search the doc leg (design + procedure notes).

Index: Parvas/database/doc_index.duckdb → doc_index(path, line_no, line_text[, embedding]).
v1 lexical via ILIKE; if an embedding column exists and is populated, semantic
mode ranks by cosine (bge-m3 Q8_0 @ :8734).

Usage:
  doc_query.py "parva"            # exact lexical (default)
  doc_query.py "parva" --semantic # semantic if embeddings exist
  doc_query.py --list             # indexed files
  doc_query.py --stats            # row counts, staleness
  doc_query.py --check            # drift vs doc/ mtimes (exit 1 if stale)

Exit codes: 0 ok, 1 index missing/stale, 2 usage.
"""
import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402

ROOT = parva_io.ROOT
DOC_DB = ROOT / "Parvas" / "database" / "doc_index.duckdb"
DOC_GLOBS = ("doc/design/**/*.md", "doc/procedures/**/*.md")
HTTP_URL = "http://127.0.0.1:8734/v1/embeddings"
SESSION = requests.Session()
SESSION.trust_env = False  # localhost servers: never route via env http_proxy
SESSION.headers.update({"Connection": "close"})
REQUEST_TIMEOUT = 60
RETRIES = 3


def _doc_lines():
    lines = []
    for globpat in DOC_GLOBS:
        for p in sorted(ROOT.glob(globpat)):
            if p.name.startswith("."):
                continue
            for i, raw in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                t = raw.strip()
                if t:
                    lines.append((str(p.relative_to(ROOT)), i, t))
    return lines


def check():
    if not Path(DOC_DB).exists():
        print(f"doc index missing ({DOC_DB})")
        return 1
    con = duckdb.connect(str(DOC_DB), read_only=True)
    total = con.execute("SELECT COUNT(*) FROM doc_index").fetchone()[0]
    has_emb = "embedding" in {r[0] for r in con.execute("DESCRIBE doc_index").fetchall()}
    emb = con.execute("SELECT COUNT(*) FROM doc_index WHERE embedding IS NOT NULL").fetchone()[0] if has_emb else 0
    con.close()
    # freshness vs input mtime
    newest = 0.0
    for globpat in DOC_GLOBS:
        for p in ROOT.glob(globpat):
            newest = max(newest, p.stat().st_mtime)
    stamp = Path(DOC_DB).stat().st_mtime
    stale = newest > stamp + 1
    print(f"lines={total} embedded={emb} input_newer={stale} (embedding column: {'yes' if has_emb else 'no'})")
    return 1 if stale else 0


def embed_query(q):
    last_err = None
    for attempt in range(RETRIES):
        try:
            r = SESSION.post(HTTP_URL, json={"input": [q]}, timeout=REQUEST_TIMEOUT)
            r.raise_for_status()
            return np.array(r.json()["data"][0]["embedding"], dtype="float32")
        except (requests.RequestException, ValueError, KeyError) as e:
            last_err = e
            if attempt == RETRIES - 1:
                raise RuntimeError(f"embed failed: {last_err}")
    raise RuntimeError(f"embed failed: {last_err}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="?")
    ap.add_argument("--semantic", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--expand", action="store_true")
    args = ap.parse_args()

    if args.check:
        return check()
    if not Path(DOC_DB).exists():
        print(f"doc index missing ({DOC_DB}) — run: make doc-fresh APPLY=1")
        return 1

    con = duckdb.connect(str(DOC_DB), read_only=True)

    if args.stats:
        r = check()
        con.close()
        return r
    if args.list:
        for (p,) in con.execute("SELECT DISTINCT path FROM doc_index ORDER BY path").fetchall():
            print(p)
        con.close()
        return 0
    if not args.query:
        ap.print_help()
        con.close()
        return 2

    has_emb = "embedding" in {r[0] for r in con.execute("DESCRIBE doc_index").fetchall()}
    if args.semantic:
        if not has_emb:
            print("error: doc_index has no embedding column (v1 lexical only)", file=sys.stderr)
            con.close()
            return 1
        qv = embed_query(args.query)
        rows = con.execute(
            "SELECT path, line_no, line_text, embedding FROM doc_index WHERE embedding IS NOT NULL"
        ).fetchall()
        scored = []
        for path, line_no, line_text, emb in rows:
            if emb is None:
                continue
            v = np.asarray(emb, dtype="float32")
            denom = (np.linalg.norm(qv) * np.linalg.norm(v)) or 1.0
            scored.append((float(np.dot(qv, v) / denom), path, line_no, line_text))
        scored.sort(key=lambda x: -x[0])
        for s, path, line_no, line_text in scored[: args.limit]:
            excerpt = line_text if args.expand else line_text[:120] + ("…" if len(line_text) > 120 else "")
            print(f"  {s:.3f}  {path}:{line_no}")
            print(f"      {excerpt}")
    else:
        rows = con.execute(
            """SELECT path, line_no, line_text FROM doc_index
               WHERE line_text ILIKE '%' || ? || '%'
               ORDER BY path, line_no LIMIT ?""",
            [args.query, args.limit],
        ).fetchall()
        n = 0
        for path, line_no, line_text in rows:
            n += 1
            excerpt = line_text if args.expand else line_text[:120] + ("…" if len(line_text) > 120 else "")
            print(f"  {path}:{line_no}")
            print(f"      {excerpt}")
        if n == 0:
            print("(no lexical matches)")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
