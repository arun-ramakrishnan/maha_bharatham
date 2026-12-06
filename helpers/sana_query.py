#!/usr/bin/env python3
"""Unified query front door for the sanathanam Mahābhārata corpus.

Mirrors the findata-graph helper shape (master_query / convo_query):
one CLI, several modes, exact typed-key lookups never fall through to
fuzzy search.

Modes:
  sana_query.py "<text>"          semantic top-k verse retrieval (default)
  sana_query.py --exact 1.174.4   typed-key exact lookup (no fuzzy fallback)
  sana_query.py --status          corpus status: rows, embedded, sanskrit coverage
  sana_query.py --topk N          semantic mode result count (default 8)
  sana_query.py --parva N         parva number (default 1; per-parva DB)

Exit codes: 0 ok; 1 not-in-store (exact); 2 bad key / usage.
"""
import argparse
import re
import sys
from pathlib import Path

import duckdb
import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402

HTTP_URL = "http://127.0.0.1:8734/v1/embeddings"
KEY_RE = re.compile(r"^(?:1\.)?(\d+)\.(\d+)$")

_db_path = None
PARVA = 1  # set from --parva in main(); used for display prefixes


def db_connect():
    try:
        return duckdb.connect(str(_db_path), read_only=True)
    except duckdb.IOException as e:
        print(f"duckdb read-only attach failed ({_db_path}) — writer lock held:")
        print(f"  {e}")
        print("hint: a background embed/attach is running; query later, or")
        print("      run `sana_fresh.py --check` to see drift.")
        sys.exit(1)


def embed_http(texts):
    r = requests.post(HTTP_URL, json={"input": list(texts)}, timeout=120)
    r.raise_for_status()
    return np.array([d["embedding"] for d in r.json()["data"]])


def cmd_status():
    db = db_connect()
    total = db.execute("SELECT COUNT(*) FROM verses").fetchone()[0]
    emb = db.execute("SELECT COUNT(*) FROM verses WHERE embedding IS NOT NULL").fetchone()[0]
    sk = db.execute("SELECT COUNT(*) FROM verses WHERE sanskrit IS NOT NULL").fetchone()[0]
    bori = db.execute("SELECT COUNT(*) FROM verses WHERE bori_ce IS NOT NULL").fetchone()[0]
    print(f"verses            : {total}")
    print(f"embedded (vec)    : {emb}")
    print(f"sanskrit attached  : {sk}")
    print(f"bori_ce cross-ref : {bori}")
    db.close()
    return 0


def cmd_exact(key):
    m = KEY_RE.match(key.strip())
    if not m:
        print(f"bad key {key!r}; expected e.g. 1.174.4")
        return 2
    adh, verse = int(m.group(1)), int(m.group(2))
    db = db_connect()
    rows = db.execute(
        "SELECT adhyaya, verse, verse_end, english, sanskrit, bori_ce "
        "FROM verses WHERE adhyaya = ? AND verse = ?",
        [adh, verse],
    ).fetchall()
    if not rows:
        print(f"not in store: {key}")
        db.close()
        return 1
    for a, v, vend, en, sk, bori in rows:
        print(f"[{PARVA}.{a}.{v}]" + (f"–{vend}" if vend != v else ""))
        if bori:
            print(f"  BORI CE: {bori}")
        if en:
            print(f"  EN: {en}")
        if sk:
            print(f"  SK: {sk}")
    db.close()
    return 0


def cmd_semantic(q, k):
    db = db_connect()
    vec = embed_http([q])[0]
    rows = db.execute(
        """
        SELECT adhyaya, verse, verse_end, english, sanskrit,
               list_cosine_similarity(CAST(embedding AS FLOAT[]), ?) AS sim
        FROM verses
        WHERE embedding IS NOT NULL
        ORDER BY sim DESC
        LIMIT ?
        """,
        [vec.tolist(), k],
    ).fetchall()
    print(f"query: {q}  (backend=http :8734)\n")
    for adh, v, vend, en, sk, sim in rows:
        print(f"[{PARVA}.{adh}.{v}] sim={sim:.3f}")
        if en:
            print("  EN:", " ".join(en.split())[:220])
        if sk:
            print("  SK:", sk[:120])
        print()
    db.close()
    return 0


def main():
    global _db_path, PARVA
    ap = argparse.ArgumentParser(description="sanathanam verse query front door")
    ap.add_argument("query", nargs="?", help="semantic query text")
    ap.add_argument("--exact", metavar="KEY", help="typed-key exact lookup (1.174.4)")
    ap.add_argument("--status", action="store_true", help="corpus status")
    ap.add_argument("--topk", type=int, default=8)
    ap.add_argument("--parva", type=int, default=1)
    args = ap.parse_args()

    try:
        _short, _dir, _db_path = parva_io.parva_info(args.parva)
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)
    PARVA = args.parva

    if args.status:
        sys.exit(cmd_status())
    if args.exact:
        sys.exit(cmd_exact(args.exact))
    if not args.query:
        ap.print_help()
        sys.exit(2)
    sys.exit(cmd_semantic(args.query, args.topk))


if __name__ == "__main__":
    main()
