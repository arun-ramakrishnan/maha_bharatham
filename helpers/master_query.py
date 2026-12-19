#!/usr/bin/env python3
"""master-query: federated front door over all sanathanam search legs.

Legs (v1):
  sana   — source verses (Parvas/database/shlokas.duckdb, unified `verses` table
           with a parva column; helpers/merge_verses_db.py)
  katha  — story renders (Parvas/database/katha.duckdb, `sections` table)
  doc    — design/procedure docs (Parvas/database/doc_index.duckdb, `doc_index` table)

Semantic mode embeds the query via bge-m3 Q8_0 (:8734) for verse/katha/doc,
and via granite (:8735, 384-d) for the apparatus leg only (operator ruling
2026-12-08), ranks each leg's rows by cosine similarity, and groups hits by
leg.  --flat
merges into one score-ranked list.  --exact switches to lexical ILIKE
substring search (no server needed).  --rrf fuses a lexical leg with the
cosine leg per sana hit (k=60); --aliases expands canonical names
(Karṇa→Rādheya…) before embedding/lexing.

Usage:
  master_query.py "Agni's curse"                # grouped, semantic
  master_query.py "curse" --exact               # lexical across all legs
  master_query.py "x" --legs katha,sana         # select legs
  master_query.py "story renders" --legs git    # live git-log leg (no index)
  master_query.py "x" --parva 2                 # sana leg: parva filter
  master_query.py "x" --flat --limit 20         # single ranked list
  master_query.py --stats                        # leg availability + row counts
  master_query.py --fresh                        # per-leg staleness report (exit 1 if stale)
  master_query.py --citing 1.42.8                # reverse story citation lookup

Exit codes: 0 ok, 1 missing/stale required leg, 2 usage.
"""
import argparse
import math
import re
import subprocess
import sys
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import name_aliases
import parva_io

HTTP_URL = "http://127.0.0.1:8734/v1/embeddings"
APPARATUS_URL = "http://127.0.0.1:8735/v1/embeddings"  # granite, apparatus only
ROOT = parva_io.ROOT
KATHA_DB = ROOT / "Parvas" / "database" / "katha.duckdb"
DOC_DB = ROOT / "Parvas" / "database" / "doc_index.duckdb"
SESSION = requests.Session()
SESSION.trust_env = False  # localhost servers: never route via env http_proxy
SESSION.headers.update({"Connection": "close"})
REQUEST_TIMEOUT = 60
RETRIES = 3


# --------------------------------------------------------------------------- #
# legs
# --------------------------------------------------------------------------- #
def sana_legs():
    """Single unified verse leg (per-parva DBs are frozen merge inputs)."""
    return [(0, "sana", parva_io.SHLOKAS_DB)]


def all_legs():
    legs = sana_legs()
    legs.append((0, "apparatus", KATHA_DB))
    legs.append((0, "katha", KATHA_DB))
    legs.append((0, "doc", DOC_DB))
    legs.append((0, "git", None))  # db=None: live `git log`, always fresh
    return legs


def leg_exists(db_path):
    return True if db_path is None else Path(db_path).exists()


def _freshness(db_path):
    """(stale, row_count, embedded_count) for a duckdb leg."""
    if not Path(db_path).exists():
        return True, 0, 0
    try:
        con = duckdb.connect(str(db_path), read_only=True)
    except duckdb.IOException:
        return True, -1, -1
    try:
        tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        if "sections" in tables:
            total = con.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
            emb = con.execute(
                "SELECT COUNT(*) FROM sections WHERE embedding IS NOT NULL"
            ).fetchone()[0]
        elif "shlokas" in tables:
            total = con.execute("SELECT COUNT(*) FROM shlokas").fetchone()[0]
            emb = con.execute(
                "SELECT COUNT(*) FROM shlokas WHERE embedding IS NOT NULL"
            ).fetchone()[0]
        elif "doc_index" in tables:
            total = con.execute("SELECT COUNT(*) FROM doc_index").fetchone()[0]
            emb = total  # lexical-only v1
        else:
            return True, 0, 0
    finally:
        con.close()
    return (total == 0 or emb != total), total, emb


def embed_query(q, url=HTTP_URL, dim=1024):
    last_err = None
    for attempt in range(RETRIES):
        try:
            r = SESSION.post(url, json={"input": [q]}, timeout=REQUEST_TIMEOUT)
            r.raise_for_status()
            return np.array(r.json()["data"][0]["embedding"], dtype="float32")
        except (requests.RequestException, ValueError, KeyError) as e:
            last_err = e
            if attempt == RETRIES - 1:
                raise RuntimeError(f"embed failed: {last_err}")
    raise RuntimeError(f"embed failed: {last_err}")


def embed_apparatus_query(q):
    """Query vector for the granite-only apparatus leg (384-d, :8735)."""
    v = embed_query(q, url=APPARATUS_URL, dim=384)
    if len(v) != 384:
        raise RuntimeError(f"apparatus query dim {len(v)} != 384")
    return v


def cosine(q, v):
    v = np.asarray(v, dtype="float32")
    denom = (np.linalg.norm(q) * np.linalg.norm(v)) or 1.0
    return float(np.dot(q, v) / denom)


# --------------------------------------------------------------------------- #
# per-leg search
# --------------------------------------------------------------------------- #
def _connect(db):
    try:
        return duckdb.connect(str(db), read_only=True)
    except duckdb.IOException as e:
        print(f"  [{Path(db).name}] read-only attach failed — writer lock held (embed/rebuild busy):", file=sys.stderr)
        print(f"    {e}", file=sys.stderr)
        return None


def _sana_chunk_leg(con, qvs, pfilter, ncut):
    """Chunk-level cosine leg -> ranked (parva, adhyaya, verse) keys, or []
    when shloka_chunks is absent/empty in scope."""
    try:
        rows = con.execute(
            "SELECT parva, adhyaya, verse, embedding FROM shloka_chunks "
            "WHERE embedding IS NOT NULL" + pfilter
        ).fetchall()
    except duckdb.Error:
        return []
    if not rows:
        return []
    best = {}
    for qv in qvs:
        qn = qv / max(float(np.linalg.norm(qv)), 1e-9)
        for rp, adh, v, emb in rows:
            e = np.asarray(emb, dtype="float32")
            s = float(np.dot(e, qn) / max(float(np.linalg.norm(e)), 1e-9))
            kx = (rp, adh, v)
            if s > best.get(kx, -1.0):
                best[kx] = s
    return [kx for kx, _s in sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))[:ncut]]


def search_sana(qvs, q, db, topk, exact, parva=None, rrf=True, aliases=True,
                chunks=True, wlex=2.0, label="sana"):
    """Search the unified verse store (parva-scoped or full)."""
    hits = []
    if not leg_exists(db):
        hits.append((label, None, f"index missing ({db})", 0.0, ""))
        return hits
    con = _connect(db)
    if con is None:
        hits.append((label, None, f"locked (writer busy: {Path(db).name})", 0.0, ""))
        return hits
    pfilter = f" AND parva = {int(parva)}" if parva else ""
    try:
        if exact:
            rows = con.execute(
                """SELECT parva, adhyaya, verse, english, sanskrit, page
                   FROM shlokas
                   WHERE (english_folded ILIKE '%' || ? || '%'
                      OR sanskrit ILIKE '%' || ? || '%')"""
                + pfilter
                + """
                   ORDER BY parva, adhyaya, verse LIMIT ?""",
                [name_aliases.fold(q), q, topk],
            ).fetchall()
            for rparva, adhyaya, verse, english, sanskrit, page in rows:
                hits.append(
                    (
                        label,
                        f"{rparva}.{adhyaya}.{verse}",
                        (english or sanskrit or "")[:160],
                        1.0,
                        f"page {page}" if page else "",
                    )
                )
        else:
            rows = con.execute(
                "SELECT parva, adhyaya, verse, english, sanskrit, "
                "english_folded, page, embedding "
                "FROM shlokas WHERE embedding IS NOT NULL" + pfilter
            ).fetchall()
            if not rows:
                return hits
            embs = np.vstack([np.asarray(r[7], dtype="float32") for r in rows])
            embs = embs / np.maximum(np.linalg.norm(embs, axis=1, keepdims=True), 1e-9)
            sims = None
            for qv in qvs:
                qn = qv / max(float(np.linalg.norm(qv)), 1e-9)
                s = embs @ qn
                sims = s if sims is None else np.maximum(sims, s)
            cos_leg = list(np.argsort(-sims))
            sim_by_idx = {i: float(sims[i]) for i in cos_leg}
            if rrf:
                terms = set(re.findall(r"\w+", name_aliases.fold(q)))
                if aliases:
                    terms |= name_aliases.extra_terms(q)
                lex_scored = []
                for i, r in enumerate(rows):
                    en = r[5] or (r[3] or "").lower()
                    skt = (r[4] or "").lower()
                    c = sum(1 for t in terms if t in en or t in skt)
                    if c:
                        lex_scored.append((i, c))
                lex_scored.sort(key=lambda kv: (-kv[1], kv[0]))
                lex_leg = [i for i, _c in lex_scored]
                legs = [cos_leg, lex_leg]
                if chunks:
                    rowkey_by_idx = {(r[0], r[1], r[2]): i for i, r in enumerate(rows)}
                    ck = _sana_chunk_leg(con, qvs, pfilter, len(rows))
                    if ck:
                        legs.append([rowkey_by_idx[kx] for kx in ck if kx in rowkey_by_idx])
                fused = {}
                for li, leg in enumerate(legs):
                    w = wlex if li == 1 else 1.0  # legs[1] is the lexical leg
                    for rank, i in enumerate(leg):
                        fused[i] = fused.get(i, 0.0) + w / (60 + rank + 1)
                top_idx = [
                    i for i, _s in sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))[:topk]
                ]
            else:
                top_idx = cos_leg[:topk]
            for i in top_idx:
                rparva, adhyaya, verse, english, sanskrit, _folded, page, _emb = rows[i]
                tag = f"{rparva}.{adhyaya}.{verse}"
                hits.append(
                    (
                        label,
                        tag,
                        (english or sanskrit or "")[:160],
                        sim_by_idx[i],
                        f"page {page}" if page else "",
                    )
                )
    finally:
        con.close()
    return hits


def search_katha(qv, q, topk, exact):
    hits = []
    if not leg_exists(KATHA_DB):
        return [("katha", None, f"index missing ({KATHA_DB})", 0.0, "")]
    con = _connect(KATHA_DB)
    if con is None:
        return [("katha", None, "locked (writer busy)", 0.0, "")]
    try:
        if exact:
            rows = con.execute(
                """SELECT file, heading, verse_range, text FROM sections
                   WHERE text ILIKE '%' || ? || '%' OR heading ILIKE '%' || ? || '%'
                   ORDER BY rowid LIMIT ?""",
                [q, q, topk],
            ).fetchall()
            for file_, heading, verse_range, text in rows:
                hits.append(("katha", f"{file_}:{heading}", text[:160], 1.0, verse_range or ""))
        else:
            rows = con.execute(
                "SELECT file, heading, verse_range, text, embedding FROM sections WHERE embedding IS NOT NULL"
            ).fetchall()
            scored = []
            for file_, heading, verse_range, text, emb in rows:
                if emb is None:
                    continue
                scored.append((cosine(qv, emb), file_, heading, verse_range, text))
            scored.sort(key=lambda x: -x[0])
            for s, file_, heading, verse_range, text in scored[:topk]:
                hits.append(("katha", f"{file_}:{heading}", text[:160], s, verse_range or ""))
    finally:
        con.close()
    return hits


PARVA_NAMES = {1: "Adi", 2: "Sabha", 3: "Vana"}
_COMBINING = re.compile(r"[\u0300-\u036f]+")


def _fold_fast(text):
    """NFD + strip Latin combining marks + lower (C-speed chunks).

    Corpus-wide per query, so it cannot afford name_aliases.fold's
    per-char generator (~1.2 s); this is ~0.4 s over the apparatus
    corpus and identical for Latin-script text. Devanagari marks are
    kept (folding stays English-only, design law P4.1).
    """
    return _COMBINING.sub("", unicodedata.normalize("NFD", text)).lower()


def search_apparatus(qv, q, topk, exact, aqvs=None, aliases=True, wlex=2.0):
    """Editorial apparatus leg: chapter intros, spread summaries, commentary.

    Lives in katha.duckdb's `apparatus` table (see helpers/apparatus_fresh.py)
    — separate leg because its rows are story-unit prose, not verses.
    Semantic scoring uses the GRANITE column only (:8735 query vector);
    all other legs keep their bge-m3 vectors (:8734).

    `aqvs` (alias variants) are scored max-over-variants like the verse leg.
    The cosine leg is fused with a lexical leg (folded, idf-weighted
    term overlap over title+text, aliases expanded) via RRF (k=60,
    lexical weight `wlex`,
    serving default 2.0) — on the 41-anchor apparatus golden set this
    fusion is worth adhyaya±1 MRR 0.293 (cosine+dedup) -> 0.565
    (eval_golden.py --apparatus --rrf --dedup, folded+idf lexical).
    Whitened vectors lift cosine-only paraphrase retrieval (0.344) but
    lose under fusion (0.393) and lose badly on named queries (12-query
    A/B MRR@10 0.421 vs 0.546 raw), so NO serving leg uses them; the
    white column + helpers/whiten_apparatus.py are experiment-only
    (design §8). This leg deliberately stays on raw granite.

    Results are deduplicated by (parva, adhyaya): a chapter row, its spread
    rows and its commentary rows all describe the same passage, so without
    dedup the top-3 becomes three views of one chapter and loses breadth.
    The displayed tag is taken from the chapter row of the passage when
    one exists (a meaningful title beats "Spread 10"); the snippet text
    stays the best-matching row's own text.
    """
    hits = []
    if not leg_exists(KATHA_DB):
        return [("apparatus", None, f"index missing ({KATHA_DB})", 0.0, "")]
    vecs = [v for v in (aqvs or []) if v is not None] or ([qv] if qv is not None else [])
    if not exact and not vecs:
        return [("apparatus", None, "granite query vector unavailable (:8735)", 0.0, "")]
    con = _connect(KATHA_DB)
    if con is None:
        return [("apparatus", None, "locked (writer busy)", 0.0, "")]
    try:
        if exact:
            rows = con.execute(
                """SELECT parva, kind, adhyaya, verse_lo, verse_hi, upaparva,
                          title, text FROM apparatus
                   WHERE text ILIKE '%' || ? || '%'
                   ORDER BY parva, adhyaya, verse_lo LIMIT ?""",
                [q, topk],
            ).fetchall()
        else:
            cols = {r[1] for r in con.execute(
                "PRAGMA table_info(apparatus)").fetchall()}
            if "embedding_granite" not in cols:
                return [("apparatus", None, "no granite apparatus column yet", 0.0, "")]
            rows = con.execute(
                """SELECT parva, kind, adhyaya, verse_lo, verse_hi, upaparva,
                          title, text, embedding_granite FROM apparatus
                   WHERE embedding_granite IS NOT NULL
                   ORDER BY parva, adhyaya, verse_lo, kind"""
            ).fetchall()

        def _tag_extra(r):
            p_, kind_, adh_, vlo_, vhi_, upa_, title_, _text = r[:8]
            rng_ = f"{adh_}.{vlo_}" + (f"–{vhi_}" if vhi_ and vhi_ != vlo_ else "")
            tag_ = f"[aparva {upa_ or ''} {kind_} {rng_}] {title_ or ''}".strip()
            return tag_, f"{PARVA_NAMES.get(p_, 'P' + str(p_))} {rng_}"

        if exact:
            seen_e = set()
            for r in rows:
                key_e = (r[0], r[2])
                if key_e in seen_e:
                    continue
                seen_e.add(key_e)
                tag_e, extra_e = _tag_extra(r)
                hits.append(("apparatus", tag_e, (r[7] or "")[:160], 1.0, extra_e))
                if len(hits) >= topk:
                    break
            return hits

        # semantic: cosine (max over alias variants) fused with lexical via RRF
        V = np.vstack([np.asarray(r[8], dtype="float32") for r in rows])
        Vn = V / np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-9)
        Q = np.vstack([np.asarray(v, dtype="float32") for v in vecs])
        Q = Q / np.maximum(np.linalg.norm(Q, axis=1, keepdims=True), 1e-9)
        sims = (Vn @ Q.T).max(axis=1)
        cos_rank = list(np.argsort(-sims))
        terms = sorted(set(re.findall(r"\w+", _fold_fast(q))))
        if aliases:
            terms = sorted(set(terms) | name_aliases.extra_terms(q))
        # folded, idf-weighted term overlap: folding makes ascii query
        # terms match diacritic row text (draupadi ~ draupadī); idf stops
        # stopwords ("the", "in") from tying every row at the same count.
        present = []
        df = dict.fromkeys(terms, 0)
        for i_, r in enumerate(rows):
            hay_ = _fold_fast(f"{r[6] or ''} {r[7] or ''}")
            hits_ = [t for t in terms if t in hay_]
            if hits_:
                present.append((i_, hits_))
                for t in hits_:
                    df[t] += 1
        n_rows = len(rows)
        lex_scored = [
            (i_, sum(math.log((n_rows + 1) / (df[t] + 1)) + 1.0 for t in hits_))
            for i_, hits_ in present
        ]
        lex_scored.sort(key=lambda kv: (-kv[1], kv[0]))
        lex_rank = [i_ for i_, _c in lex_scored]
        fused = {}
        for w_, ranking_ in ((1.0, cos_rank), (wlex, lex_rank)):
            for rank_, i_ in enumerate(ranking_):
                fused[i_] = fused.get(i_, 0.0) + w_ / (60 + rank_ + 1)
        fused_rank = sorted(fused, key=lambda i_: -fused[i_])
        chapter_of = {}
        for i_, r in enumerate(rows):
            if r[1] == "chapter":
                chapter_of[(r[0], r[2])] = i_
        seen = set()
        for i_ in fused_rank:
            r = rows[i_]
            key = (r[0], r[2])
            if key in seen:
                continue
            seen.add(key)
            rep = rows[chapter_of[key]] if key in chapter_of else r
            tag, extra = _tag_extra(rep)
            hits.append(("apparatus", tag, (r[7] or "")[:160], fused[i_], extra))
            if len(hits) >= topk:
                break
    finally:
        con.close()
    return hits


def search_doc(qv, q, topk, exact):
    hits = []
    if not leg_exists(DOC_DB):
        return [("doc", None, f"index missing ({DOC_DB})", 0.0, "")]
    con = _connect(DOC_DB)
    if con is None:
        return [("doc", None, "locked (writer busy)", 0.0, "")]
    has_emb = "embedding" in {r[0] for r in con.execute("DESCRIBE doc_index").fetchall()}
    if not exact and not has_emb:
        con.close()
        return [("doc", None, "no doc embeddings (v1 lexical only) — use --exact", 0.0, "")]
    try:
        if exact:
            rows = con.execute(
                """SELECT path, line_no, line_text FROM doc_index
                   WHERE line_text ILIKE '%' || ? || '%'
                   ORDER BY rowid LIMIT ?""",
                [q, topk],
            ).fetchall()
            for path, line_no, line_text in rows:
                hits.append(("doc", f"{path}:{line_no}", line_text, 1.0, ""))
        else:
            rows = con.execute(
                "SELECT path, line_no, line_text, embedding FROM doc_index WHERE embedding IS NOT NULL"
            ).fetchall()
            scored = []
            for path, line_no, line_text, emb in rows:
                if emb is None:
                    continue
                scored.append((cosine(qv, emb), path, line_no, line_text))
            scored.sort(key=lambda x: -x[0])
            for s, path, line_no, line_text in scored[:topk]:
                hits.append(("doc", f"{path}:{line_no}", line_text, s, ""))
    finally:
        con.close()
    return hits


# --------------------------------------------------------------------------- #
# git leg (live `git log`, no index — repo is small; port findata's
# git_search.db embeds only when history grows past ~100 commits)
# --------------------------------------------------------------------------- #
GIT_STOP = {
    "the", "and", "for", "with", "what", "when", "did", "does",
    "was", "were", "our", "his", "her", "into", "from", "that", "this",
}


def search_git(q, topk, label="git"):
    """Lexical live leg: term-overlap score over commit subject (×2) + body."""
    terms = [
        w for w in re.findall(r"[a-z0-9]+", q.lower())
        if len(w) > 2 and w not in GIT_STOP
    ]
    if not terms:
        return []
    try:
        out = subprocess.run(
            ["git", "log", "--format=%H%x09%ad%x09%s%x00%b%x00", "--date=short"],
            capture_output=True, text=True, cwd=str(ROOT), check=True,
        ).stdout
    except subprocess.CalledProcessError as e:
        print(f"[git] git log failed: {e.stderr.strip()}", file=sys.stderr)
        return []
    parts = out.split("\x00")  # [hdr, body, hdr, body, ..., ""]
    scored = []
    for i in range(0, len(parts) - 1, 2):
        hdr, body = parts[i].strip(), parts[i + 1]
        if hdr.count("\t") < 2:
            continue
        sha, date, subject = hdr.split("\t", 2)
        hay_s, hay_b = subject.lower(), body.lower()
        s_hits = sum(1 for t in terms if t in hay_s)
        b_hits = sum(1 for t in terms if t in hay_b)
        score = (2 * s_hits + b_hits) / (2 * len(terms))
        if score <= 0:
            continue
        files = subprocess.run(
            ["git", "show", "--name-only", "--format=", sha],
            capture_output=True, text=True, cwd=str(ROOT), check=True,
        ).stdout.split()
        scored.append((score, sha, date, subject, files))
    scored.sort(key=lambda r: (-r[0], r[2]))  # score desc, then newest first
    hits = []
    for score, sha, date, subject, files in scored[:topk]:
        tag = f"{sha[:8]} {date}"
        extra = "files: " + (", ".join(files[:3]) + (f" +{len(files) - 3}" if len(files) > 3 else "") if files else "—")
        hits.append((label, tag, subject, score, extra))
    return hits


# --------------------------------------------------------------------------- #
# cross-leg fusion (P3.6): rank-based RRF over every leg's own top-k, so a
# story-section hit (katha, analytical vocabulary) and its anchored verse
# (sana, store vocabulary) surface in ONE list.
# --------------------------------------------------------------------------- #
RRF_K = 60


def rrf_fuse(all_hits):
    """Fuse per-leg ranked lists into one list; score = Σ 1/(k + rank)."""
    by_leg = {}
    for hit in all_hits:
        by_leg.setdefault(hit[0], []).append(hit)
    fused = {}
    for hits in by_leg.values():
        for rank, hit in enumerate(hits, 1):
            key = (hit[1], hit[2])
            prev, best = fused.get(key, (0.0, hit))
            fused[key] = (prev + 1.0 / (RRF_K + rank), best)
    return sorted(
        ((score, best) for _key, (score, best) in fused.items()),
        key=lambda t: -t[0],
    )


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def cmd_stats(legs):
    for _p, label, db in legs:
        if db is None:
            print(f"{label:10s} live (git log, no index)")
            continue
        if not leg_exists(db):
            print(f"{label:10s} missing ({db})")
            continue
        stale, total, emb = _freshness(db)
        print(
            f"{label:10s} rows={total} embedded={emb} "
            f"{'STALE' if stale else 'fresh'}"
        )


def cmd_fresh(legs):
    rc = 0
    for _p, label, db in legs:
        if db is None:
            print(f"{label:10s} live (git log, no index)")
            continue
        if not leg_exists(db):
            print(f"{label:10s} MISSING ({db})")
            rc = 1
            continue
        stale, total, emb = _freshness(db)
        state = "STALE" if stale else "fresh"
        if stale:
            rc = 1
        print(f"{label:10s} rows={total} embedded={emb} {state}")
    return rc


def main():
    ap = argparse.ArgumentParser(description="federated search front door")
    ap.add_argument("query", nargs="?", default=None)
    ap.add_argument("--exact", action="store_true", help="lexical ILIKE (no server)")
    ap.add_argument("--legs", default=None, help="comma list: sana,apparatus,katha,doc,git")
    ap.add_argument("--no-apparatus", action="store_true",
                    help="drop the apparatus leg (editorial prose; on by default)")
    ap.add_argument("--parva", type=int, default=None, help="sana leg parva filter (None = all)")
    ap.add_argument("--topk", type=int, default=8)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--flat", action="store_true", help="single ranked list")
    ap.add_argument("--age-guard", type=int, default=None, help="skip legs older than N days")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="staleness report")
    ap.add_argument("--expand", action="store_true", help="print longer excerpts")
    ap.add_argument("--rrf", action=argparse.BooleanOptionalAction, default=True,
                    help="fuse lexical leg with cosine leg (sana, k=60; default on)")
    ap.add_argument("--aliases", action=argparse.BooleanOptionalAction, default=True,
                    help="canonical-name query expansion (sana; default on)")
    ap.add_argument("--chunks", action=argparse.BooleanOptionalAction, default=True,
                    help="chunk-level leg when shloka_chunks is populated (sana; default on)")
    ap.add_argument("--wlex", type=float, default=2.0,
                    help="sana lexical-leg RRF weight (default 2.0; 1.0 = equal vote)")
    ap.add_argument("--fuse", action="store_true", help="cross-leg RRF: one ranked list over all legs (k=60)")
    ap.add_argument("--citing", metavar="P.A.V",
                    help="reverse lookup: stories that cite/quote a verse")
    args = ap.parse_args()

    if args.citing:
        import katha_query
        return katha_query.cmd_citing(args.citing)
    if args.stats:
        cmd_stats(all_legs())
        return 0
    if args.fresh:
        return cmd_fresh(all_legs())
    if not args.query:
        ap.print_help()
        return 2

    legs = all_legs()
    if args.legs:
        wanted = {x.strip() for x in args.legs.split(",")}
        selected = []
        for l in legs:
            if l[1] in wanted or any(l[1].startswith(w + ":") for w in wanted):
                selected.append(l)
        legs = selected
        found = {l[1] for l in legs}
        missing = set()
        for w in wanted:
            if w not in found and not any(f.startswith(w + ":") for f in found):
                missing.add(w)
        if missing:
            print(f"unknown leg(s): {sorted(missing)}", file=sys.stderr)
            return 2

    if args.age_guard:
        now = datetime.now(UTC)
        filtered = []
        for _p, label, db in legs:
            if db is None:
                filtered.append((_p, label, db))
                continue
            if not leg_exists(db):
                filtered.append((_p, label, db))
                continue
            age_days = (now - datetime.fromtimestamp(Path(db).stat().st_mtime, tz=UTC)).days
            if age_days > args.age_guard:
                print(f"[age-guard] skipping {label} (index {age_days}d old)", file=sys.stderr)
            else:
                filtered.append((_p, label, db))
        legs = filtered

    qvs = []
    if not args.exact:
        try:
            variants = name_aliases.variants(args.query) if args.aliases else [args.query]
            qvs = [embed_query(v) for v in variants]
        except RuntimeError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1

    aqvs = None
    if (not args.exact and not args.no_apparatus
            and any(l[1] == "apparatus" for l in legs)):
        avars = name_aliases.variants(args.query) if args.aliases else [args.query]
        try:
            aqvs = [embed_apparatus_query(v) for v in avars]
        except RuntimeError as e:
            print(f"warning: apparatus leg unavailable — {e}", file=sys.stderr)

    all_hits = []
    for _p, label, db in legs:
        if not leg_exists(db):
            print(f"[{label}] index missing ({db})", file=sys.stderr)
            continue
        if label == "apparatus" and args.no_apparatus:
            continue
        if label == "doc":
            hits = search_doc(qvs[0] if qvs else None, args.query, args.topk, args.exact)
        elif label == "katha":
            hits = search_katha(qvs[0] if qvs else None, args.query, args.topk, args.exact)
        elif label == "apparatus":
            hits = search_apparatus(qvs[0] if qvs else None, args.query,
                                    args.topk, args.exact, aqvs=aqvs,
                                    aliases=args.aliases, wlex=args.wlex)
        elif label == "git":
            hits = search_git(args.query, args.topk)
        else:
            hits = search_sana(
                qvs, args.query, db, args.topk, args.exact,
                parva=args.parva, rrf=args.rrf, aliases=args.aliases,
                chunks=args.chunks, wlex=args.wlex, label=label,
            )
        all_hits.extend(hits)

    if args.fuse:
        fused = rrf_fuse(all_hits)[: args.limit or len(all_hits)]
        print(f"\n=== fused (cross-leg RRF k={RRF_K}) ===")
        for score, (label, tag, text, _s, extra) in fused:
            excerpt = text if args.expand else text[:120] + ("…" if len(text) > 120 else "")
            print(f"  {score:.4f}  [{label}] {tag}  {extra}")
            print(f"      {excerpt}")
        return 0

    if not args.flat:
        by_leg = {}
        for hit in all_hits:
            by_leg.setdefault(hit[0], []).append(hit)
        for label in [l[1] for l in legs]:
            if label not in by_leg:
                continue
            print(f"\n=== {label} ===")
            for _label, tag, text, score, extra in by_leg[label]:
                if tag is None:
                    print(f"  {text}")
                    continue
                excerpt = text if args.expand else text[:120] + ("…" if len(text) > 120 else "")
                print(f"  {score:.3f}  {tag}  {extra}")
                print(f"      {excerpt}")
    else:
        flat = sorted(all_hits, key=lambda h: -h[3])[: args.limit or len(all_hits)]
        print("\n=== flat (RRF-style by score) ===")
        for label, tag, text, score, extra in flat:
            if tag is None:
                print(f"  {score:.3f}  [{label}] {text}")
                continue
            excerpt = text if args.expand else text[:120] + ("…" if len(text) > 120 else "")
            print(f"  {score:.3f}  [{label}] {tag}  {extra}")
            print(f"      {excerpt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
