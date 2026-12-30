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
  katha_query.py --list        list indexed files + sections (with a
                                --upaparva/--adhyaya/--file scope: one line
                                per story file)
  katha_query.py --stats       index status: rows, embedded, header columns,
                                section-kind and story_citations counts
  katha_query.py --kind KIND   filter by controlled section_kind (e.g.
                                storyline, translation, story_analysis)
  katha_query.py --citing P.A.V  reverse lookup: stories citing/quoting a verse
  katha_query.py --topk N      semantic mode result count (default 8)
  katha_query.py --parva N     filter by parva (default all)
  katha_query.py --upaparva N  filter by the story header's upaparva
  katha_query.py --adhyaya N   filter by the story header's adhyaya
  katha_query.py --file TEXT   filter by a path fragment of the story file
                                (its full path == the header's sources[0].resource)

The header/path filters work in every mode and combine.

Exit codes: 0 ok; 1 index missing, no --exact hit, or a header filter on an
index built before the story headers; 2 usage error.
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
from validators.ontology import CITATION_KINDS, SECTION_KINDS

HTTP_URL = "http://127.0.0.1:8734/v1/embeddings"
ROOT = parva_io.ROOT
KATHA_DB = ROOT / "Parvas" / "database" / "katha.duckdb"
MISSING_HINT = "run `katha_fresh.py --apply` to build the index"
# story-header columns promoted onto every section row by katha_fresh
# (doc/okf/story.v1.json); an index built before the headers lacks them
META_COLS = ("upaparva", "adhyaya")
META_HINT = ("this index predates the story-header columns — run "
             "`katha_fresh.py --update` (or `make katha-fresh`), then retry")
KIND_COL = "section_kind"
KIND_HINT = ("this index predates the section_kind column — run "
             "`katha_fresh.py --update` (or `make katha-fresh`), then retry")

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


def _scope(parva, upaparva=None, adhyaya=None, filesub=None, kind=None):
    """Optional scope as (conditions, params); AND-join the conditions."""
    conds, params = [], []
    for cond, val in (
        ("parva = ?", parva),
        ("upaparva = ?", upaparva),
        ("adhyaya = ?", adhyaya),
        ("file ILIKE ?", f"%{filesub}%" if filesub else None),
        (f"{KIND_COL} = ?", kind),
    ):
        if val:
            conds.append(cond)
            params.append(val)
    return conds, params


def _scope_label(conds, params):
    """Human-readable scope for result lines, e.g. `upaparva=svayamvara`."""
    out = []
    for c, v in zip(conds, params, strict=True):
        key = c.split()[0]
        out.append(f"file~{v.strip('%')}" if key == "file" else f"{key}={v}")
    return ", ".join(out)


def _section_cols(db):
    return {r[0] for r in db.execute("DESCRIBE sections").fetchall()}


def _has_meta_cols(db):
    """True once the index carries the story-header columns."""
    cols = _section_cols(db)
    return all(c in cols for c in META_COLS)


def _has_kind_col(db):
    return KIND_COL in _section_cols(db)


def _meta_ready(db, conds):
    """False (after printing the hint) when a header filter meets an old index."""
    cols = _section_cols(db)
    if not any(c.startswith(META_COLS) for c in conds):
        return True
    if all(c in cols for c in META_COLS):
        return True
    print(META_HINT)
    return False


def _kind_ready(db, conds):
    """False (after printing the hint) when a --kind filter meets an old index."""
    if not any(c.startswith(KIND_COL) for c in conds):
        return True
    if _has_kind_col(db):
        return True
    print(KIND_HINT)
    return False


def _report_empty(db, conds, params):
    """Footer for a scoped query whose SCOPE itself matches no section."""
    where = " AND ".join(conds)
    if not conds or db.execute(
        f"SELECT COUNT(*) FROM sections WHERE {where}", params
    ).fetchone()[0]:
        return
    print(f"the scope itself matches nothing: {_scope_label(conds, params)}")
    if _has_meta_cols(db):
        ups = [r[0] for r in db.execute(
            "SELECT DISTINCT upaparva FROM sections ORDER BY 1").fetchall()
               if r[0]]
        print(f"indexed upaparvas ({len(ups)}): " + ", ".join(ups))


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
    if _has_meta_cols(db):
        ups, adhs = db.execute(
            "SELECT COUNT(DISTINCT upaparva), COUNT(DISTINCT adhyaya) FROM sections"
        ).fetchone()
        print(f"header cols    : upaparva {ups} distinct, adhyaya {adhs} distinct")
    else:
        print(f"header cols    : missing ({META_HINT})")
    if _has_kind_col(db):
        krows = db.execute(
            f"SELECT {KIND_COL}, COUNT(*) FROM sections GROUP BY 1 "
            "ORDER BY 2 DESC, 1"
        ).fetchall()
        print("section kinds  : " + ", ".join(f"{k}={n}" for k, n in krows))
        other = sum(n for k, n in krows if k == "other")
        print(f"unclassified   : other={other}")
    else:
        print(f"section kinds  : missing ({KIND_HINT})")
    try:
        rows = db.execute(
            "SELECT relation, COUNT(*), COUNT(DISTINCT story_file) "
            "FROM story_citations GROUP BY 1 ORDER BY 1"
        ).fetchall()
        total = sum(n for _r, n, _f in rows)
        print("story citations: " + f"{total} edges: " + ", ".join(
            f"{r}={n} ({f} files)" for r, n, f in rows
        ))
    except duckdb.CatalogException:
        print("story citations: missing (run katha_fresh.py --update)")
    db.close()
    return 0


def cmd_list(parva, upaparva=None, adhyaya=None, filesub=None, kind=None):
    db = db_connect()
    conds, params = _scope(parva, upaparva, adhyaya, filesub, kind)
    if not _meta_ready(db, conds) or not _kind_ready(db, conds):
        db.close()
        return 1
    where = (" WHERE " + " AND ".join(conds)) if conds else ""
    if upaparva or adhyaya or filesub or kind:
        # a header/path scope is a browsing request: one line per story file
        rows = db.execute(
            f"SELECT file, COUNT(*) FROM sections{where} GROUP BY file ORDER BY file",
            params,
        ).fetchall()
        for f, n in rows:
            print(f"{f}  ({n} sections)")
        _report_empty(db, conds, params)
    else:
        kind_expr = KIND_COL if _has_kind_col(db) else "NULL"
        rows = db.execute(
            f"SELECT file, heading, verse_range, {kind_expr} "
            f"FROM sections{where} ORDER BY file, id",
            params,
        ).fetchall()
        cur = None
        for f, h, vr, k in rows:
            if f != cur:
                print(f"\n# {f}")
                cur = f
            label = f"[{k}] " if k else ""
            print(f"  {label}{h}  {vr or ''}")
    db.close()
    return 0


def cmd_exact(term, parva, upaparva=None, adhyaya=None, filesub=None, kind=None):
    db = db_connect()
    conds, params = _scope(parva, upaparva, adhyaya, filesub, kind)
    if not _meta_ready(db, conds) or not _kind_ready(db, conds):
        db.close()
        return 1
    where = " WHERE text ILIKE ?" + "".join(f" AND {c}" for c in conds)
    params = [f"%{term}%", *params]
    kind_expr = KIND_COL if _has_kind_col(db) else "NULL"
    n = db.execute(f"SELECT COUNT(*) FROM sections{where}", params).fetchone()[0]
    rows = db.execute(
        f"SELECT file, heading, verse_range, text, {kind_expr} FROM sections{where} "
        "ORDER BY file, id LIMIT 20",
        params,
    ).fetchall()
    if not rows:
        print(f"not in index: {term}")
        _report_empty(db, conds, params[1:])
        db.close()
        return 1
    for f, h, vr, text, k in rows:
        ktag = f" [{k}]" if k else ""
        print(f"[{vr or ''}]{ktag} {f} :: {h}")
        snippet = " ".join(text.split())[:180]
        print(f"  {snippet}")
    if n > len(rows):
        print(f"… in {n} sections; showing the first {len(rows)} — "
              "narrow with --adhyaya / --file")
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


def _has_embed_kind_col(db):
    cols = {r[0] for r in db.execute("DESCRIBE sections").fetchall()}
    return "embed_kind" in cols


def _rrf_topk(legs, k, wlex=WLEX):
    """Reciprocal-rank fusion; legs[1] is the lexical leg (weighted)."""
    fused = {}
    for j, hits in enumerate(legs):
        w = wlex if j == 1 else 1.0  # legs[1] is the lexical leg
        for i, kx in enumerate(hits):
            fused[kx] = fused.get(kx, 0.0) + w / (RRF_K + i + 1)
    return sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))


def cmd_semantic(q, k, parva, wlex, upaparva=None, adhyaya=None, filesub=None, kind=None):
    db = db_connect()
    conds, params = _scope(parva, upaparva, adhyaya, filesub, kind)
    if not _meta_ready(db, conds) or not _kind_ready(db, conds):
        db.close()
        return 1
    vec = embed_http([q])[0]
    ncut = max(k * 5, 40)
    tail = "".join(f" AND {c}" for c in conds)
    kind_expr = KIND_COL if _has_kind_col(db) else "NULL"
    base = (f"SELECT parva, file, heading, verse_range, text, {kind_expr} "
            f"FROM sections WHERE embedding IS NOT NULL{tail}")

    # semantic leg: SQL-side cosine cut over the same candidate space
    cossql = (f"SELECT parva, file, heading, verse_range, text, {kind_expr}, "
              "list_cosine_similarity(CAST(embedding AS FLOAT[]), ?) AS sim "
              f"FROM sections WHERE embedding IS NOT NULL{tail}"
              " ORDER BY sim DESC LIMIT ?")
    # Option-1 dual-kind legs: full-text vectors vs trunc1200 vectors are
    # ranked separately and RRF-fused (never mixed raw cosine); a missing
    # embed_kind column (pre-migration index) degrades to the single leg.
    if _has_embed_kind_col(db):
        full_sql = cossql.replace(
            "WHERE embedding IS NOT NULL",
            "WHERE embedding IS NOT NULL AND (embed_kind IS NULL OR embed_kind = 'full')")
        trunc_sql = cossql.replace(
            "WHERE embedding IS NOT NULL",
            "WHERE embedding IS NOT NULL AND embed_kind = 'trunc1200'")
        full_rows = db.execute(full_sql, [vec.tolist(), *params, ncut]).fetchall()
        trunc_rows = db.execute(trunc_sql, [vec.tolist(), *params, ncut]).fetchall()
    else:
        full_rows = db.execute(cossql, [vec.tolist(), *params, ncut]).fetchall()
        trunc_rows = []
    cos_rows = full_rows + trunc_rows
    lex_rows = db.execute(base, params).fetchall()

    # hybrid fusion (sana_query parity): bge cosine leg + lexical leg
    full_leg = [(r[1], r[2]) for r in full_rows]
    trunc_leg = [(r[1], r[2]) for r in trunc_rows]
    cos_leg = [kx for kx, _s in _rrf_topk([full_leg, trunc_leg], ncut, 1.0)]
    sim_by_key = {(r[1], r[2]): r[6] for r in cos_rows}
    terms = set(re.findall(r"\w+", name_aliases.fold(q)))
    lex_leg = _lexical_leg(lex_rows, terms)[:ncut]
    fused = _rrf_topk([cos_leg, lex_leg], k, wlex)
    meta = {}
    for r in cos_rows:
        meta.setdefault((r[1], r[2]), r[:6])
    for r in lex_rows:
        meta.setdefault((r[1], r[2]), r)

    scope = f"  scope: {_scope_label(conds, params)}" if conds else ""
    print(f"query: {q}{scope}  "
          f"(hybrid: bge :8734 + lexical rrf over {len(lex_rows)} sections)\n")
    for kx, fscore in fused[:k]:
        _pv, f, h, vr, text, sec_kind = meta[kx]
        sim = sim_by_key.get(kx)
        score = f"sim={sim:.3f}" if sim is not None else "lex"
        print(f"[{vr or ''}] {score} rrf={fscore:.4f}  {f}")
        ktag = f"[{sec_kind}] " if sec_kind else ""
        print(f"  {ktag}{h}")
        snippet = " ".join(text.split())[:240]
        print(f"  {snippet}")
        print()
    if not fused:
        _report_empty(db, conds, params)
    db.close()
    return 0


def parse_verse_spec(spec: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"\s*(\d{1,2})\.(\d{1,3})\.(\d{1,3})\s*", spec or "")
    if not m:
        raise ValueError(f"expected verse reference P.A.V, got {spec!r}")
    return tuple(int(x) for x in m.groups())


def query_citations(
    parva: int,
    adhyaya: int,
    verse: int,
    relation: str | None = None,
    kind: str | None = None,
) -> list[tuple]:
    db = db_connect()
    try:
        try:
            rows = db.execute(
                "SELECT story_file, section_kind, parva, adhyaya, verse_start, "
                "verse_end, relation FROM story_citations "
                "WHERE parva = ? AND adhyaya = ? AND verse_start <= ? "
                "AND verse_end >= ? ORDER BY story_file, relation, verse_start, verse_end",
                [parva, adhyaya, verse, verse],
            ).fetchall()
        except duckdb.CatalogException:
            print("story_citations table missing — run `katha_fresh.py --update`")
            return []
        out = [
            r
            for r in rows
            if (relation is None or r[6] == relation)
            and (kind is None or r[1] == kind)
        ]
        return out
    finally:
        db.close()


def cmd_citing(spec: str, relation: str | None = None, kind: str | None = None) -> int:
    try:
        parva, adhyaya, verse = parse_verse_spec(spec)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    rows = query_citations(parva, adhyaya, verse, relation=relation, kind=kind)
    if not rows:
        print(f"no story citations for {parva}.{adhyaya}.{verse}")
        return 0
    files = {r[0] for r in rows}
    print(f"{len(rows)} citation edge(s) across {len(files)} story file(s) for "
          f"{parva}.{adhyaya}.{verse}:")
    for file_, sec_kind, rp, ra, lo, hi, rel_ in rows:
        rng = f"{rp}.{ra}.{lo}" if lo == hi else f"{rp}.{ra}.{lo}-{hi}"
        label = f"{sec_kind or 'frontmatter'}/{rel_}"
        print(f"  {file_}  [{label}]  {rng}")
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
    ap.add_argument("--upaparva", metavar="NAME",
                    help="filter by the story header's upaparva (e.g. svayamvara)")
    ap.add_argument("--adhyaya", type=int, metavar="N",
                    help="filter by the story header's adhyaya")
    ap.add_argument("--file", metavar="TEXT",
                    help="filter by a path fragment (e.g. svayamvara_1_217_41-45)")
    ap.add_argument("--kind", choices=SECTION_KINDS,
                    help="filter by controlled section_kind")
    ap.add_argument("--citing", metavar="P.A.V",
                    help="reverse lookup: stories that cite/quote a verse")
    ap.add_argument("--relation", choices=CITATION_KINDS,
                    help="with --citing: restrict to primary/quoted/claim")
    args = ap.parse_args()
    scope = (args.upaparva, args.adhyaya, args.file, args.kind)

    if args.citing:
        sys.exit(cmd_citing(args.citing, relation=args.relation, kind=args.kind))
    if args.stats:
        sys.exit(cmd_stats())
    if args.list:
        sys.exit(cmd_list(args.parva, *scope))
    if args.exact:
        sys.exit(cmd_exact(args.exact, args.parva, *scope))
    if not args.query:
        ap.print_help()
        sys.exit(2)
    sys.exit(cmd_semantic(args.query, args.topk, args.parva, args.wlex, *scope))


if __name__ == "__main__":
    main()
