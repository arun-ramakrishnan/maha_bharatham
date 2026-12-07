#!/usr/bin/env python3
"""Golden retrieval evaluation for a parva's verse index.

Queries are semantic (English/Sanskrit, conceptual) with expected anchor
verses. We compute top-10 retrieval and report whether any expected verse
appears, plus mean reciprocal rank.

Backend: the unified verse store `Parvas/shlokas.duckdb` (--parva N scopes
every query to that parva; vectors live in per-model columns — embeds
already stored, only query embeds hit servers). `--model gemma` evaluates
the side column `embedding_gemma` (768-d) with query vectors from the
same model (for A/B trials). `--model gemma512` uses the
matryoshka-truncated derivative `embedding_gemma512` (512-d: slice
0:512 + L2 re-normalise, findata recipe) with query vectors derived
identically.

Usage:
  python3 eval_golden.py [--parva N] [--golden path] [--model bge|gemma|gemma512]
"""
import argparse
import json
import re
import sys
from pathlib import Path

import duckdb
import numpy as np
import requests

SESSION = requests.Session()
SESSION.trust_env = False  # localhost llama-server: never route via env http_proxy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "helpers"))
import parva_io  # noqa: E402
import name_aliases  # noqa: E402

PORTS = {"bge": 8734, "gemma": 8732, "gemma512": 8732, "granite": 8733}
MRL = {"gemma": 768, "gemma512": 512}


def http_url(model):
    return f"http://127.0.0.1:{PORTS[model]}/v1/embeddings"


def embed(text, model):
    r = SESSION.post(http_url(model), json={"input": [text]}, timeout=60)
    r.raise_for_status()
    vec = np.array(r.json()["data"][0]["embedding"])
    if model in MRL and len(vec) > MRL[model]:
        vec = vec[: MRL[model]]
        vec = vec / np.linalg.norm(vec)
    return vec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=1)
    ap.add_argument("--db", type=Path, default=None, help="override store (default Parvas/shlokas.duckdb)")
    ap.add_argument("--golden", type=Path, default=None)
    ap.add_argument("--model", choices=sorted(PORTS), default="bge")
    ap.add_argument("--column", default=None, help="override stored-vector column (e.g. embedding_gemma384)")
    ap.add_argument("--rrf", action="store_true", help="hybrid: fuse lexical leg + cosine leg via RRF (k=60)")
    ap.add_argument("--lex", action="store_true", help="lexical leg ONLY (no embeds, no server)")
    ap.add_argument("--wlex", type=float, default=2.0, metavar="W", help="RRF weight of the lexical leg (default 2.0 = serving default; cosine stays 1.0)")
    ap.add_argument("--wlex", type=float, default=1.0, metavar="W", help="RRF weight of the lexical leg (cosine stays 1.0)")
    ap.add_argument("--aliases", action="store_true", help="query-side canonical-name expansion (max sim over variants)")
    ap.add_argument("--window", type=int, default=0, metavar="N", help="also report MRR accepting verse±N (same adhyaya)")
    ap.add_argument("--chunks", action="store_true", help="cosine leg over shloka_chunks (chunk-level vectors)")
    args = ap.parse_args()

    try:
        short, parva_dir, _per_parva_db = parva_io.parva_info(args.parva)
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)

    db = duckdb.connect(str(args.db or parva_io.SHLOKAS_DB))
    pfilter = f" WHERE parva = {int(args.parva)}"
    and_pfilter = f" AND parva = {int(args.parva)}"
    golden_path = args.golden or (parva_dir / "golden_queries.json")
    col = args.column or {
        "bge": "embedding",
        "gemma": "embedding_gemma",
        "gemma512": "embedding_gemma512",
        "granite": "embedding_granite",
    }[args.model]
    if args.chunks:
        have = db.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'shloka_chunks'"
        ).fetchone()[0]
        if not have:
            print("no shloka_chunks table — run helpers/chunk_verses.py first", file=sys.stderr)
            sys.exit(1)
        n = db.execute(f"SELECT COUNT(*) FROM shloka_chunks WHERE {col} IS NOT NULL{and_pfilter}").fetchone()[0]
        if not n:
            print(f"no vectors in shloka_chunks.{col} — run helpers/chunk_verses.py --model first", file=sys.stderr)
            sys.exit(1)
    else:
        n = db.execute(f"SELECT COUNT(*) FROM shlokas WHERE {col} IS NOT NULL{and_pfilter}").fetchone()[0]
        if not n:
            print(f"no vectors in {col} — run helpers/embed_alt.py first", file=sys.stderr)
            sys.exit(1)
    unit = "chunks" if args.chunks else "verses"
    print(f"indexed {unit}: {n} (model={args.model})\n")

    scores = []
    scores_w = []
    GOLDEN_QUERIES = json.loads(golden_path.read_text(encoding="utf-8"))

    # numpy legs (RRF / aliases / chunks): load the whole vector universe
    # + lexical text once (vector columns live in the DB — no re-embed).
    if args.rrf or args.aliases or args.chunks or args.lex:
        vec_rows = db.execute(
            f"SELECT adhyaya, verse, {col} FROM shlokas WHERE {col} IS NOT NULL{and_pfilter} ORDER BY adhyaya, verse"
        ).fetchall()
        vk = [(a, v) for a, v, _ in vec_rows]
        V = np.vstack([np.asarray(r, dtype="float32") for _, _, r in vec_rows])
        V = V / np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-9)
        lex_rows = db.execute(
            "SELECT adhyaya, verse, english, sanskrit FROM shlokas" + pfilter + " ORDER BY adhyaya, verse"
        ).fetchall()
        lex_by_key = {(a, v): (en.lower(), (sk or "").lower()) for a, v, en, sk in lex_rows}
        if args.chunks:
            crows = db.execute(
                f"SELECT adhyaya, verse, {col} FROM shloka_chunks WHERE {col} IS NOT NULL{and_pfilter} ORDER BY adhyaya, verse"
            ).fetchall()
            ck = [(a, v) for a, v, _ in crows]
            C = np.vstack([np.asarray(r, dtype="float32") for _, _, r in crows])
            C = C / np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-9)

    def cosine_leg(vecs):
        """verse-level cosine; max over query variants (aliases)."""
        best = None
        for v in vecs:
            q = v / max(float(np.linalg.norm(v)), 1e-9)
            sims = V @ q
            best = sims if best is None else np.maximum(best, sims)
        order = np.argsort(-best)
        return [vk[i] for i in order]

    def chunk_leg(vecs):
        """chunk-level cosine; each verse enters at its best chunk's rank."""
        best = None
        for v in vecs:
            q = v / max(float(np.linalg.norm(v)), 1e-9)
            sims = C @ q
            best = sims if best is None else np.maximum(best, sims)
        per_verse = {}
        for i in np.argsort(-best):
            if ck[i] not in per_verse:
                per_verse[ck[i]] = i
        return list(per_verse.keys())

    def lexical_leg(query):
        terms = set(re.findall(r"[\w]+", query.lower()))
        if args.aliases:
            terms |= name_aliases.extra_terms(query)
        if not terms:
            return []
        scored = []
        for key, (en, sk) in lex_by_key.items():
            c = sum(1 for t in terms if t in en or t in sk)
            if c:
                scored.append((key, c))
        scored.sort(key=lambda kv: (-kv[1], kv[0]))
        return [k for k, _c in scored]

    def rrf_topk(legs, k=60, topk=10, weights=None):
        weights = weights or [1.0] * len(legs)
        fused = {}
        for w, hits in zip(weights, legs):
            for i, key in enumerate(hits):
                fused[key] = fused.get(key, 0.0) + w / (k + i + 1)
        ranked = sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))
        return [key for key, _s in ranked[:topk]]

    for g in GOLDEN_QUERIES:
        variants = name_aliases.variants(g["query"]) if args.aliases else [g["query"]]
        vecs = [] if args.lex else [embed(v, args.model) for v in variants]
        if args.lex:
            keys = lexical_leg(g["query"])[:10]
        elif args.rrf:
            legs = [chunk_leg(vecs) if args.chunks else cosine_leg(vecs), lexical_leg(g["query"])]
            keys = rrf_topk(legs, weights=[1.0, args.wlex])
        elif args.aliases or args.chunks:
            keys = (chunk_leg(vecs) if args.chunks else cosine_leg(vecs))[:10]
        else:
            rows = db.execute(
                f"""
                SELECT adhyaya, verse FROM shlokas
                WHERE {col} IS NOT NULL{and_pfilter}
                ORDER BY list_cosine_similarity(CAST({col} AS FLOAT[]), ?) DESC
                LIMIT 10
                """,
                [vecs[0].tolist()],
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
        if args.window:
            expected_w = set()
            for a, v in expected:
                for dv in range(-args.window, args.window + 1):
                    if v + dv >= 1:
                        expected_w.add((a, v + dv))
            win_rank = next((i + 1 for i, k in enumerate(keys) if k in expected_w), None)
            scores_w.append(1.0 / win_rank if win_rank else 0.0)
            print(f"    window±{args.window}: rank {win_rank}")
        if not hit:
            print(f"    top10: {keys}")

    print(f"\nMRR@10 = {np.mean(scores):.3f}  ({sum(1 for s in scores if s>0)}/{len(scores)} queries hit)")
    if args.window:
        print(
            f"MRR@10 (verse±{args.window}) = {np.mean(scores_w):.3f}  "
            f"({sum(1 for s in scores_w if s>0)}/{len(scores_w)} queries hit)"
        )
    db.close()


if __name__ == "__main__":
    main()
