#!/usr/bin/env python3
"""katha-query: search our own story renders (Parvas/**/stories/*.md).

The interpretation lens: while sana_query searches the canonical source
verses, katha_query searches the rendered story files — narrative prose,
Story Analysis, BORI CE apparatus, cross-reference notes — none of which
exists verbatim in the source.

Modes:
  katha_query.py "<text>"      hybrid top-k section retrieval (default):
                               bge semantic + lexical term-overlap, RRF-fused
  katha_query.py --exact "Agni"  lexical substring match (no fuzzy fallback)
  katha_query.py --list        list indexed files + sections
  katha_query.py --stats       index status: rows, embedded, stale
  katha_query.py --topk N      semantic mode result count (default 8)
  katha_query.py --parva N     filter by parva (default all)

Exit codes: 0 ok; 1 index missing ifstale; 2 usage error.
"""
import argparse
import re
import sys
from pathlib import Path

import duckdb
import numpy as np
import requests

SESSION = requests.Session()
SESSION.trust_env = False  # localhost llama-server: never route via env http_proxy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io
import name_aliases

HTTP_URL = "http://127.0.0.1:8734/v1/embeddings"
ROOT = parva_io.ROOT
KATHA_DB = ROOT / "Parvas" / "database" / "katha.duckdb"
MISSING_HINT = "run `katha_fresh.py --apply` to build the index"

# hybrid fusion constants — sana_query.py parity (RRF over a bge semantic
# leg and a lexical term-overlap leg; lexical carries exact-name queries,
# bge carries semantic/narrative ones — findata's granite+bm25 lesson, on
# our stronger model)
WLEX = 2.0
RRF_K = 60

# Fallback to default root when parva_io is importable but ROOT missing
if not KATHA_DB.parent.exists():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import parva_io  # type: ignore

    ROOT = parva_io.ROOT
    KATHA_DB = ROOT / "Parvas" / "database" / "katha.duckdb"


def db_connect():
    if not KATHA_DB.exists():
        print(f"katha index missing ({KATHA_DB})\n{MISSING_HINT}")
        sys.exit(1)
    try:
        return duckdb.connect(str(KATHA_DB), read_only=True)
    except duckdb.IOException as e:
        print(f"duckdb read-only attach failed ({KATHA_DB}) — writer lock held:")
        print(f"  {e}")
        print("hint: a background katha rebuild is running; retry later.")
        sys.exit(1)


def embed_http(texts):
    r = SESSION.post(HTTP_URL, json={"input": list(texts)}, timeout=120)
    r.raise_for_status()
    return np.array([d["embedding"] for d in r.json()["data"]])


def cmd_stats():
    if not KATHA_DB.exists():
        print(f"katha index missing ({KATHA_DB})\n{MISSING_HINT}")
        return 1
    db = db_connect()
    total = db.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
    emb = db.execute("SELECT COUNT(*) FROM sections WHERE embedding IS NOT NULL").fetchone()[0]
    files = db.execute("SELECT COUNT(DISTINCT file) FROM sections").fetchone()[0]
    print(f"sections       : {total}")
    print(f"embedded (vec) : {emb}")
    print(f"story files    : {files}")
    db.close()
    return 0


def cmd_list(parva):
    db = db_connect()
    sql = "SELECT file, heading, verse_range FROM sections"
    if parva:
        sql += " WHERE parva = ?"
    rows = db.execute(sql, [parva] if parva else []).fetchall()
    cur = None
    for f, h, vr in rows:
        if f != cur:
            print(f"\n# {f}")
            cur = f
        print(f"  {h}  {vr or ''}")
    db.close()
    return 0


def cmd_exact(term, parva):
    db = db_connect()
    sql = "SELECT file, heading, verse_range, text FROM sections WHERE text ILIKE ?"
    params = [f"%{term}%"]
    if parva:
        sql += " AND parva = ?"
        params.append(parva)
    sql += " ORDER BY file, heading LIMIT 20"
    rows = db.execute(sql, params).fetchall()
    if not rows:
        print(f"not in index: {term}")
        db.close()
        return 1
    for f, h, vr, text in rows:
        print(f"[{vr or ''}] {f} :: {h}")
        snippet = " ".join(text.split())[:180]
        print(f"  {snippet}")
    db.close()
    return 0


def _lexical_leg(rows, terms):
    """Ranked (file, heading) keys by term-overlap count over section text.

    rows: (parva, file, heading, verse_range, text); terms pre-folded and
    lowercased. Mirrors sana_query._lexical_leg (same scoring contract)."""
    scored = []
    for r in rows:
        en = r[4].lower()
        c = sum(1 for t in terms if t in en)
        if c:
            scored.append(((r[1], r[2]), c))
    scored.sort(key=lambda kv: (-kv[1], kv[0]))
    return [kx for kx, _c in scored]


def _rrf_topk(legs, k, wlex=WLEX):
    """Reciprocal-rank fusion; legs[1] is the lexical leg (weighted)."""
    fused = {}
    for j, hits in enumerate(legs):
        w = wlex if j == 1 else 1.0  # legs[1] is the lexical leg
        for i, kx in enumerate(hits):
            fused[kx] = fused.get(kx, 0.0) + w / (RRF_K + i + 1)
    return sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))


def cmd_semantic(q, k, parva, wlex):
    db = db_connect()
    vec = embed_http([q])[0]
    ncut = max(k * 5, 40)
    base = ("SELECT parva, file, heading, verse_range, text "
            "FROM sections WHERE embedding IS NOT NULL")
    args = []
    if parva:
        base += " AND parva = ?"
        args.append(parva)
    lex_rows = db.execute(base, args).fetchall()

    # semantic leg: SQL-side cosine cut over the same candidate space
    cossql = ("SELECT parva, file, heading, verse_range, text, "
              "list_cosine_similarity(CAST(embedding AS FLOAT[]), ?) AS sim "
              "FROM sections WHERE embedding IS NOT NULL")
    cargs = [vec.tolist()]
    if parva:
        cossql += " AND parva = ?"
        cargs.append(parva)
    cossql += " ORDER BY sim DESC LIMIT ?"
    cargs.append(ncut)
    cos_rows = db.execute(cossql, cargs).fetchall()

    # hybrid fusion (sana_query parity): bge cosine leg + lexical leg
    cos_leg = [(r[1], r[2]) for r in cos_rows]
    sim_by_key = {(r[1], r[2]): r[5] for r in cos_rows}
    terms = set(re.findall(r"\w+", name_aliases.fold(q)))
    lex_leg = _lexical_leg(lex_rows, terms)[:ncut]
    fused = _rrf_topk([cos_leg, lex_leg], k, wlex)
    meta = {}
    for r in cos_rows:
        meta.setdefault((r[1], r[2]), r[:5])  # cos_rows carry the extra sim
    for r in lex_rows:
        meta.setdefault((r[1], r[2]), r)

    print(f"query: {q}  (hybrid: bge :8734 + lexical rrf over {len(lex_rows)} sections)\n")
    for kx, fscore in fused[:k]:
        _pv, f, h, vr, text = meta[kx]
        sim = sim_by_key.get(kx)
        score = f"sim={sim:.3f}" if sim is not None else "lex"
        print(f"[{vr or ''}] {score} rrf={fscore:.4f}  {f}")
        print(f"  {h}")
        snippet = " ".join(text.split())[:240]
        print(f"  {snippet}")
        print()
    db.close()
    return 0


def main():
    ap = argparse.ArgumentParser(description="katha story-render search front door")
    ap.add_argument("query", nargs="?", help="semantic query text")
    ap.add_argument("--exact", metavar="TERM", help="lexical substring match")
    ap.add_argument("--list", action="store_true", help="list indexed sections")
    ap.add_argument("--stats", action="store_true", help="index status")
    ap.add_argument("--topk", type=int, default=8)
    ap.add_argument("--wlex", type=float, default=WLEX,
                    help="lexical-leg weight in the RRF fusion (default 2.0)")
    ap.add_argument("--parva", type=int, default=0, help="filter by parva (0=all)")
    args = ap.parse_args()

    if args.stats:
        sys.exit(cmd_stats())
    if args.list:
        sys.exit(cmd_list(args.parva))
    if args.exact:
        sys.exit(cmd_exact(args.exact, args.parva))
    if not args.query:
        ap.print_help()
        sys.exit(2)
    sys.exit(cmd_semantic(args.query, args.topk, args.parva, args.wlex))


if __name__ == "__main__":
    main()
