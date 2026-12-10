#!/usr/bin/env python3
"""Golden retrieval evaluation for a parva's verse index.

Queries are semantic (English/Sanskrit, conceptual) with expected anchor
verses. We compute top-10 retrieval and report whether any expected verse
appears, plus mean reciprocal rank.

Backend: the unified verse store `Parvas/database/shlokas.duckdb` (--parva N scopes
every query to that parva; vectors live in per-model columns — embeds
already stored, only query embeds hit servers). `--model gemma` evaluates
the side column `embedding_gemma` (768-d) with query vectors from the
same model (for A/B trials). `--model gemma512` uses the
matryoshka-truncated derivative `embedding_gemma512` (512-d: slice
0:512 + L2 re-normalise, findata recipe) with query vectors derived
identically.

`--apparatus` evaluates the editorial apparatus instead of verses: rows
live in `Parvas/database/katha.duckdb` → `apparatus` (chapter openings, spread
summaries, commentary), scored on `embedding_granite` (384-d, :8733 —
operator ruling 2026-12-08: apparatus is granite-only). Its keys are
`(parva, kind, adhyaya, verse_lo)` because the three kinds can share a
verse range; golden entries are `[parva, kind, adhyaya, verse_lo]`.

Usage:
  python3 eval_golden.py [--parva N] [--golden path] [--model bge|gemma|gemma512]
  python3 eval_golden.py --apparatus [--parva N] [--golden path] [--rrf|--lex]
"""
import argparse
import json
import math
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
KATHA_DB = parva_io.SHLOKAS_DB.parent / "katha.duckdb"


def http_url(model):
    return f"http://127.0.0.1:{PORTS[model]}/v1/embeddings"


def embed(text, model):
    r = SESSION.post(http_url(model), json={"input": [text]}, timeout=300)
    r.raise_for_status()
    vec = np.array(r.json()["data"][0]["embedding"])
    if model in MRL and len(vec) > MRL[model]:
        vec = vec[: MRL[model]]
        vec = vec / np.linalg.norm(vec)
    return vec


def apparatus_main(args):
    """Evaluate the editorial apparatus leg (katha.duckdb → apparatus).

    Keys are (parva, kind, adhyaya, verse_lo): chapter / spread /
    commentary rows can share an adhyaya and verse range, so kind is part
    of the identity. Golden entries are [parva, kind, adhyaya, verse_lo].
    """
    if args.chunks:
        print("error: --chunks is verse-store only", file=sys.stderr)
        sys.exit(2)
    db_path = args.db or KATHA_DB
    if not db_path.exists():
        print(f"error: apparatus store missing ({db_path})", file=sys.stderr)
        sys.exit(2)
    col = args.column or "embedding_granite"
    golden_path = args.golden or (KATHA_DB.parent / "eval" / "katha_golden.json")
    if not golden_path.exists():
        print(f"error: golden set missing ({golden_path})", file=sys.stderr)
        sys.exit(2)
    model = args.model

    con = duckdb.connect(str(db_path), read_only=True)
    cols = {r[1] for r in con.execute("PRAGMA table_info(apparatus)").fetchall()}
    if col not in cols:
        con.close()
        print(f"error: no {col} column in apparatus", file=sys.stderr)
        sys.exit(1)
    pf = "" if args.parva is None else f" AND parva = {int(args.parva)}"
    rows = con.execute(
        f"""SELECT parva, kind, adhyaya, verse_lo, title, text, {col}
            FROM apparatus WHERE {col} IS NOT NULL{pf}
            ORDER BY parva, kind, adhyaya, verse_lo"""
    ).fetchall()
    con.close()
    if not rows:
        print(f"error: no {col} vectors in apparatus (parva={args.parva})", file=sys.stderr)
        sys.exit(1)

    keys = [f"{p}|{k}|{a}|{v}" for p, k, a, v, _t, _x, _e in rows]
    V = np.vstack([np.asarray(r[6], dtype="float32") for r in rows])
    V = V / np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-9)
    whiten = None
    if col == "embedding_white" and not args.whiten:
        # stored whitened vectors: queries need the persisted transform
        # (helpers/whiten_apparatus.py), corpus vectors are already white.
        npz_path = db_path.parent / "apparatus_whitening.npz"
        if not npz_path.exists():
            print(f"error: {col} needs {npz_path} for query transform", file=sys.stderr)
            sys.exit(1)
        _d = np.load(npz_path)
        whiten = (_d["mu"].astype("float64"), _d["W"].astype("float64"))
    if args.whiten:
        # PCA whitening fitted on this corpus (design §7): center,
        # renormalize, rotate by inverse sqrt eigenvalues. Queries get
        # the same transform in cosine_leg below.
        mu = V.mean(axis=0)
        Vc = V - mu
        Vc = Vc / np.maximum(np.linalg.norm(Vc, axis=1, keepdims=True), 1e-9)
        cov = (Vc.astype("float64").T @ Vc.astype("float64")) / len(Vc)
        evals, evecs = np.linalg.eigh(cov)
        keep = evals > 1e-6 * evals.max()
        Wmat = evecs[:, keep] / np.sqrt(evals[keep])
        whiten = (mu, Wmat)
        V = Vc.astype("float64") @ Wmat
        V = (V / np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-9)).astype("float32")
        print(f"whitening: kept {int(keep.sum())}/{len(evals)} dims (eigen floor 1e-6*max)")
    lex_by_key = {
        key: name_aliases.fold(f"{r[4] or ''} {r[5] or ''}") for key, r in zip(keys, rows)
    }
    label = {key: f"{r[0]} {r[1]} {r[2]}.{r[3] or '–'}" for key, r in zip(keys, rows)}
    print(f"indexed apparatus rows: {len(keys)} (model={model}, column={col})\n")

    def cosine_leg(vecs):
        best = None
        for v in vecs:
            q = v / max(float(np.linalg.norm(v)), 1e-9)
            if whiten is not None:
                mu, Wmat = whiten
                q = (q.astype("float64") - mu) @ Wmat
                q = q / max(float(np.linalg.norm(q)), 1e-9)
            sims = V @ q
            best = sims if best is None else np.maximum(best, sims)
        return [keys[i] for i in np.argsort(-best)]

    def lexical_leg(query):
        # folded, idf-weighted term overlap (mirrors master_query's
        # apparatus leg): folding matches ascii terms to diacritic text;
        # idf stops stopwords tying every row at the same count.
        terms = sorted(set(re.findall(r"\w+", name_aliases.fold(query))))
        if args.aliases:
            terms = sorted(set(terms) | name_aliases.extra_terms(query))
        if not terms:
            return []
        present = []
        df = dict.fromkeys(terms, 0)
        for key, text in lex_by_key.items():
            hits = [t for t in terms if t in text]
            if hits:
                present.append((key, hits))
                for t in hits:
                    df[t] += 1
        n_docs = len(lex_by_key)
        scored = [
            (key, sum(math.log((n_docs + 1) / (df[t] + 1)) + 1.0 for t in hits))
            for key, hits in present
        ]
        scored.sort(key=lambda kv: (-kv[1], kv[0]))
        return [k for k, _s in scored]

    def rrf_topk(legs, k=60, topk=10, weights=None):
        weights = weights or [1.0] * len(legs)
        fused = {}
        for w, hits in zip(weights, legs):
            for i, key in enumerate(hits):
                fused[key] = fused.get(key, 0.0) + w / (k + i + 1)
        return [key for key, _s in sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))[:topk]]

    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    scores = []
    scores_w = []
    ranks = []
    wranks = []

    def parts(k):
        p, kind, a, _v = k.split("|")
        return int(p), int(a)

    for g in golden:
        variants = name_aliases.variants(g["query"]) if args.aliases else [g["query"]]
        if args.lex:
            full = lexical_leg(g["query"])
        else:
            vecs = [embed(v, model) for v in variants]
            cos = cosine_leg(vecs)
            full = rrf_topk([cos, lexical_leg(g["query"])], topk=len(keys),
                            weights=[1.0, args.wlex]) if args.rrf else cos
        if args.dedup or args.prefer_chapter:
            # serving keeps one row per (parva, adhyaya) — chapter, spread
            # and commentary rows describe the same passage.
            # --prefer-chapter swaps the representative for the chapter
            # row of that adhyaya (entry-point summary) at the same rank.
            chapter_of = {}
            if args.prefer_chapter:
                for k in keys:
                    if k.split("|")[1] == "chapter":
                        chapter_of[parts(k)] = k
            seen = set()
            ded = []
            for k in full:
                if parts(k) in seen:
                    continue
                seen.add(parts(k))
                ded.append(chapter_of.get(parts(k), k))
            full = ded
        found = full[:10]
        expected = [f"{e[0]}|{e[1]}|{e[2]}|{e[3]}" for e in g["expected"]]
        hit = any(ek in found for ek in expected)
        rank = next((i + 1 for i, k in enumerate(found) if k in expected), None)
        ranks.append(rank)
        scores.append(1.0 / rank if rank else 0.0)
        print(f"{'HIT ' if hit else 'MISS'} {g['query'][:60]}")
        print(f"    expected {[label.get(e, e) for e in expected]} | top1 {label.get(found[0], found[0])} | rank {rank}")
        if not hit:
            print(f"    top10: {[label.get(k, k) for k in found]}")
        if args.window:
            # apparatus window: any row in the same parva within ±N adhyayas
            # (chapter / spread / commentary on one adhyaya are all "right").
            want = {parts(e) for e in expected}
            accept = {
                k for k in keys
                if any(p == wp and abs(a - wa) <= args.window for p, a in [parts(k)] for wp, wa in want)
            }
            wrank = next((i + 1 for i, k in enumerate(found) if k in accept), None)
            wranks.append(wrank)
            scores_w.append(1.0 / wrank if wrank else 0.0)
            print(f"    window±{args.window}: rank {wrank}")
    def at(rs, n):
        return f"hit@{n} = {sum(1 for r in rs if r and r <= n)}/{len(rs)}"
    print(f"\nMRR@10 = {np.mean(scores):.3f}  ({sum(1 for s in scores if s > 0)}/{len(scores)} queries hit)  {at(ranks, 1)}  {at(ranks, 3)}")
    if args.window:
        print(
            f"MRR@10 (adhyaya±{args.window}) = {np.mean(scores_w):.3f}  "
            f"({sum(1 for s in scores_w if s > 0)}/{len(scores_w)} queries hit)  "
            f"{at(wranks, 1)}  {at(wranks, 3)}"
        )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=None,
                    help="scope to one parva (verse mode defaults to 1; apparatus mode = all)")
    ap.add_argument("--apparatus", action="store_true",
                    help="evaluate the editorial apparatus (katha.duckdb, granite) instead of verses")
    ap.add_argument("--db", type=Path, default=None, help="override store (default Parvas/database/shlokas.duckdb)")
    ap.add_argument("--golden", type=Path, default=None)
    ap.add_argument("--model", choices=sorted(PORTS), default=None,
                    help="query model (verse default bge, apparatus default granite)")
    ap.add_argument("--column", default=None, help="override stored-vector column (e.g. embedding_gemma384)")
    ap.add_argument("--rrf", action="store_true", help="hybrid: fuse lexical leg + cosine leg via RRF (k=60)")
    ap.add_argument("--lex", action="store_true", help="lexical leg ONLY (no embeds, no server)")
    ap.add_argument("--wlex", type=float, default=2.0, metavar="W", help="RRF weight of the lexical leg (default 2.0 = serving default; cosine stays 1.0)")
    ap.add_argument("--aliases", action="store_true", help="query-side canonical-name expansion (max sim over variants)")
    ap.add_argument("--window", type=int, default=0, metavar="N", help="also report MRR accepting verse±N (same adhyaya)")
    ap.add_argument("--dedup", action="store_true",
                    help="apparatus: keep one row per (parva, adhyaya), like the serving leg")
    ap.add_argument("--whiten", action="store_true",
                    help="apparatus: PCA-whiten corpus+queries (fitted on the loaded corpus)")
    ap.add_argument("--prefer-chapter", action="store_true",
                    help="apparatus: dedup representative = chapter row of the adhyaya (implies --dedup)")
    ap.add_argument("--chunks", action="store_true", help="cosine leg over shloka_chunks (chunk-level vectors)")
    args = ap.parse_args()

    if args.apparatus:
        args.model = args.model or "granite"
        apparatus_main(args)
        return
    if args.parva is None:
        args.parva = 1
    args.model = args.model or "bge"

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
