#!/usr/bin/env python3
"""katha-fresh: build/refresh the katha story-render index.

Indexes every section (##-heading) of Parvas/**/stories/*.md into
Parvas/database/katha.duckdb. One row per section with parva, file, heading,
verse_range (parsed from the first heading), text, and a bge-m3 Q8_0
embedding (served @ :8734).

The story's YAML frontmatter is not section text (sectionize starts at the
first ## heading); its upaparva and adhyaya are read into per-row columns so
katha_query can filter on them.  `file` is the header's sources[0].resource.

Usage:
  katha_fresh.py --check         # report drift (exit 0 fresh / 1 stale)
  katha_fresh.py --apply         # full rebuild (drop + recreate; cached embeddings reused)
  katha_fresh.py --update        # incremental: diff by (file, heading); touch only
                                 # changed/new/vanished rows; embed only new texts

Single-writer: katha.duckdb takes one writer; --apply/--update refuse if locked.
Embeddings are cached by (sha256(text), model) in the sidecar
Parvas/database/embed_cache.duckdb (helpers/embed_cache.py) so only changed
sections re-embed.  The embedding loop uses ORDER BY rowid (the Sabhā lesson).
A `text_hash` column (sha256 of the section body, via embed_cache.text_sha)
diffs sections for --update; the hash algorithm is pinned in text_sha, so
changing it changes every hash and the cache misses deterministically.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import duckdb
import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import embed_cache as ec
import parva_io
import validators.frontmatter_schema as fs
import validators.story_citations as story_cit
from validators.ontology import classify_section_kind

HTTP_URL = "http://127.0.0.1:8734/v1/embeddings"
ROOT = parva_io.ROOT
KATHA_DB = ROOT / "Parvas" / "database" / "katha.duckdb"
STORIES_GLOB = "**/stories/*.md"

BATCH = int(os.environ.get("KATHA_BATCH", "16"))
# generous per-POST budget: a full 16-section batch can need ~150s on the
# 4-core box, and a client timeout makes llama-server DISCARD its in-flight
# tasks, so a too-tight budget turns every retry into wasted recompute
# (2026-12-13: 120s wedged the astika_42 batch forever — 5 identical
# re-posts, zero checkpoints).  Keep KATHA_BATCH sized so the wall stays
# under this budget.
REQUEST_TIMEOUT = int(os.environ.get("KATHA_REQUEST_TIMEOUT", "600"))
SESSION = requests.Session()
SESSION.trust_env = False  # localhost servers: never route via env http_proxy
SESSION.headers.update({"Connection": "close"})
RETRIES = 5
# bge-m3 tops out at 8192 tokens (~2.65 chars/token on Devanāgarī-heavy
# sections); llama-server answers longer input with 400 ("input (9483
# tokens) is larger than the max context size"), which killed run4 at
# astika_1_58_1-34 (2026-12-16 00:03). Clip before posting: the few 10k+
# char sections lose their tails in the vector, query snippets keep the
# full text.
EMBED_MAX_CHARS = int(os.environ.get("KATHA_EMBED_MAX_CHARS", "15000"))
# Option-1 truncation (operator decision 2026-12-25): NEW embeds embed only
# the first EMBED_TRUNC_CHARS chars; older full-text vectors keep
# embed_kind='full' and are never re-embedded. katha_query fuses the two
# kinds by rank (RRF), never by mixed raw cosine.
EMBED_TRUNC_CHARS = int(os.environ.get("KATHA_EMBED_TRUNC_CHARS", "1200"))
EMBED_CLIENTS = int(os.environ.get("KATHA_EMBED_CLIENTS", "2"))
EMBED_LIMIT = int(os.environ.get("KATHA_EMBED_LIMIT", "0"))
EMBED_KIND_FULL = "full"
EMBED_KIND_TRUNC = "trunc1200"


def discover_stories():
    """Return sorted list of (parva, relpath) for every story file."""
    out = []
    for p in sorted(ROOT.glob(STORIES_GLOB)):
        if p.name == "COVERAGE.md":
            continue  # tracker table, not story prose — its ## rows became
            # junk sections (the 1.1–1.6 query-time trap, fixed 2026-12-07)
        # parva: from path Parvas/<Name>_Parva/stories/...
        rel = p.relative_to(ROOT)
        parts = rel.parts
        parva = 0
        # map dir name -> parva number over the active ingested parvas
        for n in sorted(parva_io.PARVA_MAP):
            try:
                _short, _dir, _db = parva_io.parva_info(n)
            except KeyError:
                continue
            if len(parts) > 1 and parts[1] == _dir.name:
                parva = n
                break
        out.append((parva, rel.as_posix()))
    return out


def parse_verse_range(text, fallback=""):
    """First [x.y.z] or x.y.z–w pattern in a section heading/text."""
    m = re_search_range(text)
    return m.group(0) if m else fallback


def re_search_range(text):
    import re

    m = re.search(r"\d+\.\d+\.\d+(?:–\d+)?", text)
    return m


def sectionize(path):
    """Yield (heading, body) for each ##-section of a story md file."""
    current = None
    buf = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            if current is not None:
                yield current, "\n".join(buf).strip()
            current = line[3:].strip()
            buf = []
        elif line.startswith(("# ", "### ")):
            continue
        else:
            buf.append(line)
    if current is not None:
        yield current, "\n".join(buf).strip()


def embed_texts(texts, batch_no=None, nbatches=None):
    """Return np.ndarray of embeddings, one TEXT per POST, with retries.

    Per-text calls, not multi-input batches: llama.cpp's multi-input
    create_embedding accumulates every text into ONE decode, so a batch of
    heterogeneous section lengths pays near-worst-case compute per text —
    measured 4.5x slower than per-text on section mixes (findata
    local_embedder.py, embed_full_reembed S1 2026-09-06). BATCH now only
    sets the progress-log cadence.

    Client parallelism: EMBED_CLIENTS (default 2) concurrent per-text
    POSTs against the single :8734 server — measured best load config
    (1.54 texts/s, 2026-12-25 trials); order preserved via map.
    """
    from concurrent.futures import ThreadPoolExecutor

    def _one(text):
        if len(text) > EMBED_MAX_CHARS:
            print(f"  embed: clipping {len(text)}-char text to {EMBED_MAX_CHARS} "
                  f"(model context cap 8192 tokens)", flush=True)
            text = text[:EMBED_MAX_CHARS]
        last_err = None
        for attempt in range(RETRIES):
            try:
                r = requests.post(HTTP_URL, json={"input": [text]},
                                  timeout=REQUEST_TIMEOUT)
                r.raise_for_status()
                data = r.json()["data"]
                break
            except (requests.RequestException, ValueError, KeyError) as e:
                last_err = e
                if attempt == RETRIES - 1:
                    raise
                print(f"  retry {attempt + 1}/{RETRIES} ({e})", flush=True)
        else:
            raise RuntimeError(f"embed retries exhausted: {last_err}")
        return np.array([d["embedding"] for d in data])

    label = f" {batch_no}/{nbatches}" if batch_no is not None else ""
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=EMBED_CLIENTS) as ex:
        outs = list(ex.map(_one, texts))
    print(f"  [{time.strftime('%H:%M:%S')}] batch{label} done "
          f"{len(texts)}/{len(texts)} in {time.time() - t0:.1f}s", flush=True)
    return np.vstack(outs)


def parse_sections():
    """(parva, rel, heading, body) for every section of every story file."""
    out = []
    for parva, rel in discover_stories():
        path = ROOT / rel
        for heading, body in sectionize(path):
            if body:
                out.append((parva, rel, heading, body))
    return out


def _with_ordinal(rows, file_i, head_i):
    """Rows keyed (file, heading, n): n = occurrence number in the given order.

    A file may repeat an H2 (speaker lines rendered as headings, 1.195–1.200).
    Keyed by (file, heading) alone the two sections share one row and the
    diff never converges — each run sees the other body as the change — so
    every repeated heading keeps its own section.
    """
    out, seen = {}, {}
    for r in rows:
        pair = (r[file_i], r[head_i])
        n = seen.get(pair, 0)
        seen[pair] = n + 1
        out[(*pair, n)] = r
    return out


# frontmatter -> index columns (doc/okf/story.v1.json): the two scoping keys
# katha_query exposes.  The header block itself is never section text.
META_COLS = ("upaparva", "adhyaya")


def story_meta():
    """{rel: (upaparva, adhyaya)} from each story file's frontmatter header.

    A file with no (or unparsable) frontmatter maps to (None, None); the
    validation layer's frontmatter contract owns catching that.
    """
    out = {}
    for _parva, rel in discover_stories():
        fm = fs.parse_frontmatter((ROOT / rel).read_text(encoding="utf-8")) or {}
        up, adh = fm.get("upaparva"), fm.get("adhyaya")
        if adh is not None:
            try:
                adh = int(adh)
            except (TypeError, ValueError):
                raise ValueError(f"{rel}: frontmatter adhyaya is not an integer: {adh!r}") from None
        out[rel] = (None if up is None else str(up), adh)
    return out


def stored_rows(con):
    """Current index as (parva, file, heading, verse_range, text, embedding)."""
    try:
        return con.execute(
            "SELECT parva, file, heading, verse_range, text, embedding FROM sections"
        ).fetchall()
    except duckdb.CatalogException:
        return []


def _sha(t):
    # one hash home: embed_cache.text_sha is the diff key everywhere
    return ec.text_sha(t)


def _ensure_text_hash(con):
    cols = {r[0] for r in con.execute("DESCRIBE sections").fetchall()}
    if "text_hash" not in cols:
        con.execute("ALTER TABLE sections ADD COLUMN text_hash VARCHAR")
        # legacy rows: hash the stored bodies so the diff can compare
        rows = con.execute("SELECT text, id FROM sections").fetchall()
        con.executemany(
            "UPDATE sections SET text_hash = ? WHERE id = ?",
            [(_sha(t), i) for t, i in rows],
        )


def _ensure_embed_kind(con):
    """embed_kind: 'full' (pre-2026-12-25 vectors) vs 'trunc1200' (new)."""
    cols = {r[0] for r in con.execute("DESCRIBE sections").fetchall()}
    if "embed_kind" not in cols:
        con.execute("ALTER TABLE sections ADD COLUMN embed_kind VARCHAR")
        con.execute("UPDATE sections SET embed_kind = 'full' WHERE embedding IS NOT NULL")


def _ensure_meta_columns(con):
    """Add the frontmatter columns to an index built before the story headers."""
    cols = {r[0] for r in con.execute("DESCRIBE sections").fetchall()}
    if "upaparva" not in cols:
        con.execute("ALTER TABLE sections ADD COLUMN upaparva VARCHAR")
    if "adhyaya" not in cols:
        con.execute("ALTER TABLE sections ADD COLUMN adhyaya INTEGER")


def _ensure_kind_column(con):
    """Add/backfill controlled section_kind derived from each section heading."""
    cols = {r[0] for r in con.execute("DESCRIBE sections").fetchall()}
    if "section_kind" not in cols:
        con.execute("ALTER TABLE sections ADD COLUMN section_kind VARCHAR")
        rows = con.execute("SELECT id, heading FROM sections").fetchall()
        con.executemany(
            "UPDATE sections SET section_kind = ? WHERE id = ?",
            [(classify_section_kind(h), i) for i, h in rows],
        )


def _store_cells():
    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        rows = con.execute(
            "SELECT parva, adhyaya, verse, sanskrit FROM shlokas"
        ).fetchall()
    finally:
        con.close()
    return {
        (int(p), int(a), int(v)): s
        for p, a, v, s in rows
        if s is not None
    }


def expected_citation_edges():
    """Derived story_citations rows recomputed from source files + store."""
    cells = _store_cells()
    rows = []
    for _parva, rel in discover_stories():
        raw = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        rows.extend(story_cit.derive_citation_edges(raw, rel, None, cells))
    return sorted(
        set(rows),
        key=lambda r: (r[0], r[1] or "", r[2], r[3], r[4], r[5], r[6]),
    )


def rebuild_story_citations(con):
    """Rebuild the derived story↔verse citation edges table (S6)."""
    rows = expected_citation_edges()
    con.execute("DROP TABLE IF EXISTS story_citations")
    con.execute(
        """CREATE TABLE story_citations (
            story_file VARCHAR,
            section_kind VARCHAR,
            parva INTEGER,
            adhyaya INTEGER,
            verse_start INTEGER,
            verse_end INTEGER,
            relation VARCHAR
        )"""
    )
    if rows:
        con.executemany(
            "INSERT INTO story_citations VALUES (?, ?, ?, ?, ?, ?, ?)", rows
        )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_story_citations_file "
        "ON story_citations(story_file)"
    )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_story_citations_verse "
        "ON story_citations(parva, adhyaya, verse_start, verse_end)"
    )
    return len(rows)


def _embed_new(shas_texts, cache, model, label, source=None):
    """Embed the (sha, text) pairs not cached; return (have, kinds).

    Option-1 truncation: a full-text cache hit keeps kind 'full' (older
    vectors untouched); a miss embeds only text[:EMBED_TRUNC_CHARS],
    cached under the truncated text's sha, kind 'trunc1200'.
    have/kinds are keyed by the FULL-text sha.
    """
    have, kinds = {}, {}
    full_hit = ec.lookup(cache, {s for s, _t in shas_texts}, model)
    for s, _t in shas_texts:
        if s in full_hit:
            have[s] = full_hit[s]
            kinds[s] = EMBED_KIND_FULL
    tmap, ttexts = {}, {}
    for s, t in shas_texts:
        if s in have:
            continue
        tt = t[:EMBED_TRUNC_CHARS]
        ts = ec.text_sha(tt)
        tmap[s] = ts
        ttexts[ts] = tt
    have_t = dict(ec.lookup(cache, set(ttexts), model)) if ttexts else {}
    todo = [(ts, ttexts[ts]) for ts in ttexts if ts not in have_t]
    if todo:
        print(f"[{label}] embed start: {len(todo)} new texts at "
              f"{time.strftime('%Y-%m-%d %H:%M:%S')}", flush=True)
        done = ec.timeit("embed")
        nbatches = (len(todo) + BATCH - 1) // BATCH
        for i in range(0, len(todo), BATCH):
            chunk = todo[i : i + BATCH]
            vecs = embed_texts([t for _s, t in chunk], i // BATCH + 1, nbatches)
            fresh = [(chunk[k][0], vecs[k].tolist()) for k in range(len(chunk))]
            ec.store(cache, fresh, model, source=source)
            have_t.update(fresh)
            print(f"  [{time.strftime('%H:%M:%S')}] [{label}] checkpoint "
                  f"{min(i + BATCH, len(todo))}/{len(todo)}", flush=True)
        print(f"[{label}] embed end at {time.strftime('%Y-%m-%d %H:%M:%S')} — {done()}",
              flush=True)
    for s, ts in tmap.items():
        if ts in have_t:
            have[s] = have_t[ts]
            kinds[s] = EMBED_KIND_TRUNC
    return have, kinds


def build(db_path, cache_path=None):
    """Full rebuild: drop + recreate (cached embeddings reused)."""
    parsed = parse_sections()
    if not parsed:
        print("no story files found")
        return 1
    meta = story_meta()

    con = duckdb.connect(str(db_path))
    cache = ec.connect(cache_path)
    model = ec.model_label("embedding")
    # carry the previous index's vectors into the cache BEFORE the rebuild so
    # unchanged sections never re-embed (content-hash key, model-labelled)
    ec.store(cache,
             ((ec.text_sha(t), v) for t, v in
              [(r[4], r[5]) for r in stored_rows(con) if r[5] is not None]),
             model, source="sections:embedding")
    con.execute("DROP TABLE IF EXISTS sections")
    con.execute(
        """CREATE TABLE sections (
            id INTEGER,
            parva INTEGER,
            file VARCHAR,
            heading VARCHAR,
            section_kind VARCHAR,
            verse_range VARCHAR,
            text VARCHAR,
            text_hash VARCHAR,
            embedding FLOAT[],
            embed_kind VARCHAR,
            upaparva VARCHAR,
            adhyaya INTEGER
        )"""
    )
    shas = [ec.text_sha(body) for _p, _r, _h, body in parsed]
    con.executemany(
        "INSERT INTO sections (id, parva, file, heading, section_kind, verse_range, "
        "text, text_hash, upaparva, adhyaya) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                i,
                p,
                rel,
                h,
                classify_section_kind(h),
                parse_verse_range(h + "\n" + body[:240]),
                body,
                shas[i],
                *meta[rel],
            )
            for i, (p, rel, h, body) in enumerate(parsed)
        ],
    )
    have, kinds = _embed_new(list(zip(shas, [b for _p, _r, _h, b in parsed])), cache, model, "katha",
                      source="sections:embedding")
    con.executemany(
        "UPDATE sections SET embedding = ?, embed_kind = ? WHERE id = ?",
        [(have[s], kinds[s], i) for i, s in enumerate(shas)],
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_sections_file ON sections(file)")
    citation_count = rebuild_story_citations(con)
    cache.close()
    con.close()
    print(f"rebuilt sections={len(parsed)} citations={citation_count}", flush=True)
    return 0


def update(db_path, cache_path=None):
    """Incremental refresh: diff by (file, heading, occurrence); touch only the deltas.

    Natural key (file, heading, occurrence) — a repeated H2 in one file keeps
    two sections instead of merging into one row that never settles.  Falls
    back to a full rebuild when there is no usable stored table.
    """
    parsed = parse_sections()
    if not parsed:
        print("no story files found")
        return 1
    meta = story_meta()

    con = duckdb.connect(str(db_path))
    cache = ec.connect(cache_path)
    model = ec.model_label("embedding")

    try:
        _ensure_text_hash(con)
        _ensure_meta_columns(con)
        _ensure_kind_column(con)
        _ensure_embed_kind(con)
        stored_list = con.execute(
            "SELECT id, parva, file, heading, verse_range, text, text_hash, embedding, "
            "upaparva, adhyaya FROM sections ORDER BY id"
        ).fetchall()
    except duckdb.CatalogException:
        cache.close()
        con.close()
        return build(db_path, cache_path)
    if not stored_list:
        cache.close()
        con.close()
        return build(db_path, cache_path)
    # keyed (file, heading, occurrence): stored rows by id = document order
    stored = _with_ordinal(stored_list, 2, 3)
    live = _with_ordinal(parsed, 1, 2)
    new_keys = set(live)

    # seed the cache from every stored vector so unchanged texts hit
    ec.store(cache,
             ((ec.text_sha(r[5]), r[7]) for r in stored.values() if r[7] is not None),
             model, source="sections:embedding")

    # vanished sections / files
    gone = [r[0] for k, r in stored.items() if k not in new_keys]
    if gone:
        con.executemany("DELETE FROM sections WHERE id = ?", [(i,) for i in gone])

    # changed + new sections (sha256 of the body as the diff signal)
    next_id = con.execute(
        "SELECT COALESCE(MAX(id), -1) FROM sections").fetchone()[0] + 1
    changed, new = [], []
    for (rel, h, n), (p, _rel, _h, body) in live.items():
        sha = ec.text_sha(body)
        r = stored.get((rel, h, n))
        if r is None:
            new.append((p, rel, h, body, sha))
        elif r[6] != sha:
            changed.append((r[0], p, rel, h, body, sha))
    if changed:
        con.executemany(
            "UPDATE sections SET parva = ?, section_kind = ?, verse_range = ?, "
            "text = ?, text_hash = ?, embedding = NULL, embed_kind = NULL WHERE id = ?",
            [
                (
                    p,
                    classify_section_kind(h),
                    parse_verse_range(h + "\n" + body[:240]),
                    body,
                    sha,
                    i,
                )
                for (i, p, rel, h, body, sha) in changed
            ],
        )
    for j, (p, rel, h, body, sha) in enumerate(new):
        con.execute(
            "INSERT INTO sections (id, parva, file, heading, section_kind, verse_range, "
            "text, text_hash, upaparva, adhyaya) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                next_id + j,
                p,
                rel,
                h,
                classify_section_kind(h),
                parse_verse_range(h + "\n" + body[:240]),
                body,
                sha,
                *meta[rel],
            ),
        )

    # embed only changed/new texts; unchanged rows already hold vectors
    want = [(sha, body) for (_i, _p, _r, _h, body, sha) in changed]
    want += [(sha, body) for (_p, _r, _h, body, sha) in new]
    # backfill: rows whose text is already stored but whose vector is NULL —
    # e.g. a killed run committed text before its embedding loop finished;
    # the text-diff above never sees them, so repair them here.
    nulls = con.execute(
        "SELECT id, text, text_hash FROM sections WHERE embedding IS NULL"
    ).fetchall()
    want += [(r[2], r[1]) for r in nulls]
    if EMBED_LIMIT > 0:
        want = want[:EMBED_LIMIT]
    have, kinds = _embed_new(want, cache, model, "katha", source="sections:embedding")
    for (i, _p, _r, _h, _b, sha) in changed:
        if sha in have:  # EMBED_LIMIT may leave rows for the next run (backfill repairs)
            con.execute("UPDATE sections SET embedding = ?, embed_kind = ? WHERE id = ?", (have[sha], kinds[sha], i))
    for j, (_p, _r, _h, _b, sha) in enumerate(new):
        if sha in have:
            con.execute("UPDATE sections SET embedding = ?, embed_kind = ? WHERE id = ?",
                        (have[sha], kinds[sha], next_id + j))
    for (i, _t, sha) in nulls:
        if sha in have:
            con.execute("UPDATE sections SET embedding = ?, embed_kind = ? WHERE id = ?", (have[sha], kinds[sha], i))

    # header-only changes: the section text is untouched, so the text diff
    # above never sees them — sync the frontmatter columns per file
    stored_meta = {r[2]: (r[8], r[9]) for r in stored.values()}
    meta_stale = {rel for rel, have in stored_meta.items() if rel in meta and have != meta[rel]}
    for rel in sorted(meta_stale):
        con.execute(
            "UPDATE sections SET upaparva = ?, adhyaya = ? WHERE file = ?",
            [*meta[rel], rel],
        )

    con.execute("CREATE INDEX IF NOT EXISTS idx_sections_file ON sections(file)")
    citation_count = rebuild_story_citations(con)
    cache.close()
    con.close()
    print(f"update: -{len(gone)} removed, {len(changed)} changed, {len(new)} new; "
          f"{len(want)} texts embedded; {len(meta_stale)} files meta-synced; "
          f"sections={len(parsed)} citations={citation_count}", flush=True)
    return 0


def check():
    """Content-aware drift check: live re-parse vs stored sections.

    Fresh = every live section (file, heading) is stored with identical text,
    there are no vanished sections, and every stored file's upaparva/adhyaya
    match its live frontmatter.  Embedding coverage is reported but does not
    gate here (a changed section re-embeds on --update via the embed cache).
    """
    if not KATHA_DB.exists():
        print(f"katha index missing ({KATHA_DB})")
        return 1
    parsed = parse_sections()
    if not parsed:
        print("no story files found")
        return 1
    try:
        con = duckdb.connect(str(KATHA_DB), read_only=True)
    except duckdb.IOException as e:
        print(f"REFUSED: duckdb writer lock held ({e})")
        return 1
    try:
        cols = {r[0] for r in con.execute("DESCRIBE sections").fetchall()}
        has_meta = all(c in cols for c in META_COLS)
        has_kind = "section_kind" in cols
        # a pre-header index has no meta columns: read NULLs so every file
        # reports as drifted instead of crashing the gate.  The vector
        # itself is never needed here — only whether it exists.
        meta_sql = ", upaparva, adhyaya" if has_meta else ", NULL, NULL"
        kind_sql = ", section_kind" if has_kind else ", NULL"
        rows = con.execute(
            f"SELECT file, heading, text, embedding IS NOT NULL{meta_sql}{kind_sql} "
            "FROM sections ORDER BY id"
        ).fetchall()
        try:
            stored_cit = set(
                con.execute("SELECT * FROM story_citations").fetchall()
            )
            has_citations = True
        except duckdb.CatalogException:
            stored_cit = set()
            has_citations = False
    except duckdb.CatalogException:
        print("sections table missing")
        return 1
    finally:
        con.close()
    expected_cit = set(expected_citation_edges())
    citation_drift = len(expected_cit ^ stored_cit)
    # same key as update(): (file, heading, occurrence), document order
    stored = _with_ordinal(rows, 0, 1)
    live = _with_ordinal(parsed, 1, 2)
    new = [k for k in live if k not in stored]
    gone = [k for k in stored if k not in live]
    changed = [k for k in live if k in stored and stored[k][2] != live[k][3]]
    emb = sum(1 for k in live if k in stored and stored[k][3])
    # frontmatter drift: a header edit leaves the section text identical, so
    # it needs its own comparison, per file
    live_meta = story_meta()
    stored_meta = {r[0]: (r[4], r[5]) for r in rows}
    meta_drift = sum(
        1 for rel in live_meta if rel in stored_meta and stored_meta[rel] != live_meta[rel]
    )
    if has_kind:
        kind_drift = sum(
            1 for r in rows if r[6] != classify_section_kind(r[1])
        )
    else:
        kind_drift = len(rows)
    print(f"sections: live={len(live)} stored={len(stored)} new={len(new)} "
          f"gone={len(gone)} changed={len(changed)} meta_drift={meta_drift} "
          f"kind_drift={kind_drift} embedded={emb}")
    print(f"story_citations: expected={len(expected_cit)} stored={len(stored_cit)} "
          f"drift={citation_drift}")
    stale = bool(
        new
        or gone
        or changed
        or meta_drift
        or kind_drift
        or citation_drift
        or emb < len(stored)
    )
    if stale:
        print("stale — run katha_fresh --update")
    return 1 if stale else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="report drift only")
    ap.add_argument("--apply", action="store_true", help="(re)build index (full)")
    ap.add_argument("--update", action="store_true",
                    help="incremental refresh (diff by file+heading)")
    args = ap.parse_args()

    if not (args.check or args.apply or args.update):
        ap.print_help()
        sys.exit(2)

    if args.check:
        sys.exit(check())

    # mutable modes: refuse if writer lock held
    try:
        w = duckdb.connect(str(KATHA_DB))
        w.close()
    except duckdb.IOException as e:
        print(f"REFUSED: duckdb writer lock held ({e})")
        print("wait for the background embed/rebuild to finish, then retry")
        sys.exit(1)

    rc = update(KATHA_DB) if args.update else build(KATHA_DB)
    sys.exit(rc)


if __name__ == "__main__":
    main()
