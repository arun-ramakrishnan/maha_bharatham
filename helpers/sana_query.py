#!/usr/bin/env python3
"""Unified query front door for the sanathanam Mahābhārata corpus.

Mirrors the findata-graph helper shape (master_query / convo_query):
one CLI, several modes, exact typed-key lookups never fall through to
fuzzy search.

Reads the unified verse store (Parvas/database/shlokas.duckdb — one `verses`
table with a parva column; build via helpers/merge_verses_db.py).
--parva N scopes everything to one parva (default 1; 0 = all parvas).

Modes:
  sana_query.py "<text>"            semantic top-k verse retrieval (default)
  sana_query.py "<text>" --rrf      hybrid: cosine + lexical legs via RRF (k=60)
  sana_query.py "<text>" --aliases  canonical-name expansion (Karṇa→Rādheya, …)
  sana_query.py --exact 2.70.16     typed-key exact lookup (no fuzzy fallback)
  sana_query.py --status            corpus status: rows, embedded, sanskrit coverage
  sana_query.py --topk N            semantic mode result count (default 8)
  sana_query.py --parva N           parva scope (default 1; 0 = all)

Exit codes: 0 ok; 1 not-in-store (exact); 2 bad key / usage.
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
import name_aliases
import parva_io

HTTP_URL = "http://127.0.0.1:8734/v1/embeddings"
APPARATUS_URL = "http://127.0.0.1:8735/v1/embeddings"  # granite, apparatus only
# any parva prefix: "2.70.16", "70.16"
KEY_RE = re.compile(r"^(?:\d+\.)?(\d+)\.(\d+)$")
RRF_K = 60

_db_path = None
PARVA = 1  # set from --parva in main(); 0 = all parvas
WLEX = 2.0  # lexical-leg RRF weight (legs[1]); operator default 2026-12-08 — Sabha-shaped parvas favor it, Adi loss is noise-level


def db_connect():
    try:
        return duckdb.connect(str(_db_path), read_only=True)
    except duckdb.IOException as e:
        print(f"duckdb read-only attach failed ({_db_path}) — writer lock held:")
        print(f"  {e}")
        print("hint: a background embed/rebuild/merge is running; query later, or")
        print("      run `helpers/fresh.py --check` to see drift.")
        sys.exit(1)


def embed_http(texts):
    r = SESSION.post(HTTP_URL, json={"input": list(texts)}, timeout=120)
    r.raise_for_status()
    return np.array([d["embedding"] for d in r.json()["data"]])


def embed_apparatus_http(text):
    """Query vector for the granite apparatus leg only (384-d, :8735)."""
    r = SESSION.post(APPARATUS_URL, json={"input": [text]}, timeout=120)
    r.raise_for_status()
    v = np.array([d["embedding"] for d in r.json()["data"]])[0]
    if len(v) != 384:
        raise RuntimeError(f"apparatus query dim {len(v)} != 384")
    return v


def _parva_filter():
    return f" AND parva = {int(PARVA)}" if PARVA else ""


def cmd_status():
    db = db_connect()
    total = db.execute("SELECT COUNT(*) FROM shlokas").fetchone()[0]
    rows = db.execute(
        "SELECT COUNT(*) FROM shlokas WHERE parva = ?", [PARVA]
    ).fetchone()[0] if PARVA else total
    emb = db.execute(
        "SELECT COUNT(*) FROM shlokas WHERE embedding IS NOT NULL" + _parva_filter()
    ).fetchone()[0]
    sk = db.execute(
        "SELECT COUNT(*) FROM shlokas WHERE sanskrit IS NOT NULL" + _parva_filter()
    ).fetchone()[0]
    bori = db.execute(
        "SELECT COUNT(*) FROM shlokas WHERE bori_ce IS NOT NULL" + _parva_filter()
    ).fetchone()[0]
    scope = f"parva {PARVA}" if PARVA else "all parvas"
    print(f"verses (store)     : {total}")
    print(f"scope              : {scope} = {rows}")
    print(f"embedded (vec)     : {emb}")
    print(f"sanskrit attached  : {sk}")
    print(f"bori_ce cross-ref : {bori}")
    db.close()
    return 0


def cmd_exact(key):
    m = KEY_RE.match(key.strip())
    if not m:
        print(f"bad key {key!r}; expected e.g. 2.70.16")
        return 2
    adh, verse = int(m.group(1)), int(m.group(2))
    db = db_connect()
    rows = db.execute(
        "SELECT parva, adhyaya, verse, verse_end, english, sanskrit, bori_ce "
        "FROM shlokas WHERE parva = ? AND adhyaya = ? AND verse = ?",
        [PARVA, adh, verse],
    ).fetchall() if PARVA else db.execute(
        "SELECT parva, adhyaya, verse, verse_end, english, sanskrit, bori_ce "
        "FROM shlokas WHERE adhyaya = ? AND verse = ?",
        [adh, verse],
    ).fetchall()
    if not rows:
        print(f"not in store: {key}")
        db.close()
        return 1
    for rparva, a, v, vend, en, sk, bori in rows:
        print(f"[{rparva}.{a}.{v}]" + (f"–{vend}" if vend != v else ""))
        if bori:
            print(f"  BORI CE: {bori}")
        if en:
            print(f"  EN: {en}")
        if sk:
            print(f"  SK: {sk}")
    db.close()
    return 0


def _load_universe(db):
    """(keylist, normalized V, rows) for the numpy hybrid path."""
    rows = db.execute(
        "SELECT parva, adhyaya, verse, verse_end, english, sanskrit, "
        "english_folded, embedding "
        "FROM shlokas WHERE embedding IS NOT NULL" + _parva_filter()
    ).fetchall()
    V = np.vstack([np.asarray(r[7], dtype="float32") for r in rows])
    V = V / np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-9)
    keylist = [(r[0], r[1], r[2]) for r in rows]
    return keylist, V, rows


def _lexical_leg(rows, terms):
    scored = []
    for r in rows:
        en = r[6] or (r[4] or "").lower()  # english_folded, pre-lowered
        skt = (r[5] or "").lower()
        c = sum(1 for t in terms if t in en or t in skt)
        if c:
            scored.append(((r[0], r[1], r[2]), c))
    scored.sort(key=lambda kv: (-kv[1], kv[0]))
    return [kx for kx, _c in scored]


def _rrf_topk(legs, k=RRF_K, topk=8, wlex=None):
    wlex = WLEX if wlex is None else wlex
    fused = {}
    for j, hits in enumerate(legs):
        w = wlex if j == 1 else 1.0  # legs[1] is the lexical leg
        for i, kx in enumerate(hits):
            fused[kx] = fused.get(kx, 0.0) + w / (k + i + 1)
    return sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))


def _chunk_leg(db, vecs, ncut):
    """Chunk-level cosine leg -> ranked verse keys (max over chunk sims),
    or None when the chunk table is empty/absent in scope."""
    if PARVA:
        n = db.execute(
            "SELECT count(*) FROM shloka_chunks WHERE parva = ? AND embedding IS NOT NULL",
            [PARVA],
        ).fetchone()[0]
    else:
        n = db.execute(
            "SELECT count(*) FROM shloka_chunks WHERE embedding IS NOT NULL"
        ).fetchone()[0]
    if not n:
        return None
    rows = db.execute(
        "SELECT parva, adhyaya, verse, embedding FROM shloka_chunks "
        "WHERE embedding IS NOT NULL" + _parva_filter()
    ).fetchall()
    best = {}
    for qv in vecs:
        qn = qv / max(float(np.linalg.norm(qv)), 1e-9)
        for rp, adh, v, emb in rows:
            e = np.asarray(emb, dtype="float32")
            s = float(np.dot(e, qn) / max(float(np.linalg.norm(e)), 1e-9))
            kx = (rp, adh, v)
            if s > best.get(kx, -1.0):
                best[kx] = s
    order = sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))
    return [kx for kx, _s in order[:ncut]]


def _apparatus_note(vec, k=3):
    """Top apparatus notes for a GRANITE query vector (katha.duckdb).

    Reads `embedding_granite FLOAT[384]` only (:8735); other legs keep
    their bge-m3 vectors. Displayed as narrative context under the verse
    hits — never fused into verse ranks (different key space). Skips with
    a note when the store is locked (writer held by an embed/rebuild).

    Scoring is cosine-only on RAW granite: whitened vectors
    (helpers/whiten_apparatus.py) lift name-free paraphrase queries
    (adhyaya±1 MRR 0.289 -> 0.344) but DEgrade named queries (12-query
    A/B: MRR@10 0.546 raw vs 0.421 whitened; "Uttanka earrings" top hit
    becomes unrelated commentary). Real queries carry names, so this
    leg stays raw — see design §7. The white column/npz remain for
    experiments, not serving.
    """
    adb = parva_io.PARVAS / "database" / "katha.duckdb"
    if not adb.exists():
        return
    try:
        con = duckdb.connect(str(adb), read_only=True)
    except duckdb.IOException as e:
        print(f"(apparatus leg skipped: store busy — {e})")
        return
    try:
        cols = {r[1] for r in con.execute(
            "PRAGMA table_info(apparatus)").fetchall()}
        if "embedding_granite" not in cols:
            print("(apparatus context skipped: no granite column yet)")
            return
        rows = con.execute(
            "SELECT parva, kind, adhyaya, verse_lo, verse_hi, upaparva, "
            "title, text, embedding_granite FROM apparatus "
            "WHERE embedding_granite IS NOT NULL"
        ).fetchall()
        if not rows:
            return
        qn = (np.asarray(vec, dtype="float32")
              / max(float(np.linalg.norm(vec)), 1e-9))
        V = np.vstack([np.asarray(r[8], dtype="float32") for r in rows])
        Vn = V / np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-9)
        sims = Vn @ qn
        scored = [(float(sims[i]), r) for i, r in enumerate(rows)]
        scored.sort(key=lambda t: -t[0])
        seen = set()
        kept = []
        for sim, r in scored:
            key = (r[0], r[2])  # (parva, adhyaya): one view per passage
            if key in seen:
                continue
            seen.add(key)
            kept.append((sim, r))
            if len(kept) >= k:
                break
        print("— apparatus context —")
        for sim, (p, kind, adh, vlo, vhi, upa, title, text, _e) in kept:
            rng = f"{adh}.{vlo}" + (f"–{vhi}" if vhi and vhi != vlo else "")
            head = " ".join((text or "").split())[:180]
            print(f"  [apparatus {p} {kind} {rng}] {title or upa or ''}")
            print(f"    sim={sim:.3f}  {head}…")
        print()
    finally:
        con.close()


def cmd_semantic(q, k, rrf=False, aliases=False, chunks=True, wlex=None,
                 apparatus=True):
    db = db_connect()
    variants = name_aliases.variants(q) if aliases else [q]
    vecs = embed_http(variants)
    print(f"query: {q}  (backend=http :8734, parva={'all' if not PARVA else PARVA}, "
          f"rrf={rrf}, aliases={aliases}, variants={len(vecs)})\n")

    if not rrf and not aliases:
        rows = db.execute(
            """
            SELECT parva, adhyaya, verse, verse_end, english, sanskrit,
                   list_cosine_similarity(CAST(embedding AS FLOAT[]), ?) AS sim
            FROM shlokas
            WHERE embedding IS NOT NULL
            """ + _parva_filter() + """
            ORDER BY sim DESC
            LIMIT ?
            """,
            [vecs[0].tolist(), k],
        ).fetchall()
        for rparva, adh, v, vend, en, sk, sim in rows:
            print(f"[{rparva}.{adh}.{v}] sim={sim:.3f}")
            if en:
                print("  EN:", " ".join(en.split())[:220])
            if sk:
                print("  SK:", sk[:120])
            print()
        db.close()
        return 0

    keylist, V, rows = _load_universe(db)
    ncut = max(k * 5, 40)
    sims = None
    for vec in vecs:
        qn = vec / max(float(np.linalg.norm(vec)), 1e-9)
        s = V @ qn
        sims = s if sims is None else np.maximum(sims, s)
    order = np.argsort(-sims)[:ncut]
    cos_leg = [keylist[i] for i in order]
    sim_by_key = {keylist[i]: float(sims[i]) for i in order}

    terms = set(re.findall(r"\w+", name_aliases.fold(q)))
    if aliases:
        terms |= name_aliases.extra_terms(q)
    lex_leg = _lexical_leg(rows, terms)[:ncut]

    known = set(keylist)  # embedded-verse keys; chunk rows can exceed it
    legs = [cos_leg, lex_leg]
    if chunks:
        chunk_leg = _chunk_leg(db, vecs, ncut)
        if chunk_leg:
            # chunk-level hits may carry a verse whose shlokas row has a
            # NULL embedding (no universe meta) — drop them before fusion
            # rather than KeyErroring on the meta lookup below
            legs.append([kx for kx in chunk_leg if kx in known])
    fused = _rrf_topk(legs, topk=k, wlex=wlex)
    meta_by_key = {(r[0], r[1], r[2]): r for r in rows}
    for kx, fscore in fused:
        rparva, adh, v, _vend, en, skt, _folded, _emb = meta_by_key[kx]
        sim = sim_by_key.get(kx)
        score = f"sim={sim:.3f}" if sim is not None else "lex"
        print(f"[{rparva}.{adh}.{v}] {score} rrf={fscore:.4f}")
        if en:
            print("  EN:", " ".join(en.split())[:220])
        if skt:
            print("  SK:", skt[:120])
        print()
    if apparatus and rrf:
        try:
            _apparatus_note(embed_apparatus_http(q))
        except (requests.RequestException, RuntimeError) as e:
            print(f"(apparatus context skipped: granite :8735 — {e})")
    db.close()
    return 0


def main():
    global _db_path, PARVA
    ap = argparse.ArgumentParser(description="sanathanam verse query front door")
    ap.add_argument("query", nargs="?", help="semantic query text")
    ap.add_argument("--exact", metavar="KEY", help="typed-key exact lookup (2.70.16)")
    ap.add_argument("--status", action="store_true", help="corpus status")
    ap.add_argument("--topk", type=int, default=8)
    ap.add_argument("--parva", type=int, default=1, help="parva scope (1|2, 0=all)")
    ap.add_argument("--rrf", action=argparse.BooleanOptionalAction, default=True,
                    help="hybrid lexical+cosine via RRF k=60 (default on; --no-rrf for plain cosine)")
    ap.add_argument("--aliases", action=argparse.BooleanOptionalAction, default=True,
                    help="query-side canonical-name expansion (default on)")
    ap.add_argument("--chunks", action=argparse.BooleanOptionalAction, default=True,
                    help="chunk-level leg when shloka_chunks is populated (default on)")
    ap.add_argument("--wlex", type=float, default=WLEX,
                    help="lexical-leg RRF weight (default 2.0; 1.0 = equal vote)")
    ap.add_argument("--apparatus", action=argparse.BooleanOptionalAction, default=True,
                    help="apparatus-context block under verse hits (default on)")
    args = ap.parse_args()

    _db_path = parva_io.SHLOKAS_DB
    if not Path(_db_path).exists():
        print(f"unified verse store missing: {_db_path}", file=sys.stderr)
        print("build it: .venv/bin/python3 helpers/merge_verses_db.py", file=sys.stderr)
        sys.exit(2)
    PARVA = args.parva

    if args.status:
        sys.exit(cmd_status())
    if args.exact:
        sys.exit(cmd_exact(args.exact))
    if not args.query:
        ap.print_help()
        sys.exit(2)
    sys.exit(cmd_semantic(args.query, args.topk, args.rrf, args.aliases, args.chunks,
                          wlex=args.wlex, apparatus=args.apparatus))


if __name__ == "__main__":
    main()
