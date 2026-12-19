#!/usr/bin/env python3
"""apparatus_fresh — ingest the editorial apparatus (commentaries, spread
summaries, chapter summaries) from the per-parva pdftotext raw into
Parvas/database/katha.duckdb `apparatus`, then embed.

Operator ruling 2026-12-08: granite (:8735, 384-d) is the ONLY model for
apparatus — its rows are long editorial prose, where bge-m3's 1024-d model
ran at ~0.2–0.4 rows/s on this 4-core box. The legacy bge-m3 column
`embedding FLOAT[1024]` was deprecated and DROPPED (backup:
db-backups/katha_backup.pre-bge-drop.db); granite owns the single
`embedding_granite FLOAT[384]` column. Verse/katha/doc legs stay on bge.

Design: doc/design/search_enhancements.md §6 (P4.2). The apparatus is
content class no verse-derived table can carry: cross-parva pointers
(the Saukanyopākhyāna = 3.122–125 case), recension notes, plot-level
abstractions. Chapter banners also yield the upaparva name per adhyāya
(P4.3 mapping data).

Entry shapes (adi_parva_pdftotext.txt):
  chapter banner   PARVA I: ĀDIPARVA (PAULOMAPARVA) — ADHYĀYA 8
  chapter title    PARVA I: ĀDIPARVA — ADHYĀYA 8 (STORY OF RURU — ...;
                   may wrap lines, ends on a line closing the paren)
  chapter intro    prose paragraph after the title, before the verses
  spread summary   Adhyāya 1 · Spread 50 (1.1.246–250): Watching the...
  commentary       1.2.169–170 (Prabhāsa Reunion & ...): After the Vṛṣṇi...

Modes:
  --check   parse + report counts/samples, no writes (default)
  --apply   parse + rebuild the apparatus table (re-embeds only new rows:
            embeddings carried over by natural key)
  --embed   embed rows WHERE embedding_granite IS NULL (granite :8735,
            384-d). One DB writer; --concurrency N sends N POSTs in flight
            to the shared server — operator ruling 2026-12-08.

Single-writer: katha.duckdb takes one writer; --apply refuses if locked.
Two client processes cannot share the DB write lock, so parallelism lives
in --concurrency (HTTP only); llama-server (-np 2) queues the rest.
katha_fresh --apply rebuilds only `sections`, so `apparatus` survives
katha rebuilds.
"""

import argparse
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb
import requests

ROOT = Path(__file__).resolve().parent.parent
KATHA_DB = ROOT / "Parvas" / "database" / "katha.duckdb"

BATCH = 32
RETRIES = 5
REQUEST_TIMEOUT = 600  # a client timeout makes llama-server DISCARD in-flight tasks → retry recomputes the batch
CHECKPOINT_EVERY = 10  # batches
DIM_GRANITE = 384  # granite-embedding-97M-multilingual-r2
COLUMN_GRANITE = "embedding_granite"
# Whitened derivative of the granite column (helpers/whiten_apparatus.py);
# carried by natural key like granite, refilled by whiten_apparatus --apply.
DIM_WHITE = 383
COLUMN_WHITE = "embedding_white"

SESSION = requests.Session()
SESSION.trust_env = False  # localhost servers: never route via env http_proxy

CHAPTER_BANNER = re.compile(r"^PARVA [IVX]+: .+?\s*\(([^)]+)\)\s*—\s*ADHYĀYA\s*(\d+)\s*$")
CHAPTER_TITLE = re.compile(r"^PARVA [IVX]+: .+?\s*—\s*ADHYĀYA\s*(\d+)\s*\((.+)$")
# p.a.vlo–vhi (p and a may be multi-digit; vhi optional for single-verse notes)
RANGE = r"(\d+)\.(\d+)\.(\d+)(?:[–-](\d+))?"
SPREAD_SUMMARY = re.compile(
    r"^Adhyāya\s*(\d+)\s*·\s*Spread\s*(\d+)\s*\(" + RANGE + r"\):\s*(.*)$")
COMMENTARY = re.compile(
    r"^" + RANGE + r"(?:\s*(?:&|,|and)\s*(?:\d+\.\d+\.\d+(?:[–-]\d+)?|\d+(?:[–-]\d+)?))*"
    r"\s*\(([^)]+)\):\s*(.*)$")
# range-less titled commentary entry (title-colon prose block after a
# COMMENTARY banner, e.g. the Nalopākhyāna essay in Vana) — S1 orphan audit
TITLED_ENTRY = re.compile(r"^([A-Z][^:\n]{8,90}):\s+(.{40,}.*)$")
RUBRIC = re.compile(r"\(?Nīlakaṇṭha[^)]*\)?$")
VERSE_KEY = re.compile(r"^\s*†?\s*\[(\d+)\.(\d+)\.(\d+)\]")
PAGE_NO = re.compile(r"^\d{1,4}\s*$")
VERSE_BLOCK = re.compile(r"^\s*†?\s*\[\d+\.\d+\.\d+\]")
COMMENT_BANNER = re.compile(r"^COMMENTARY")


def fold(text):
    """ascii-fold: strip diacritics, lowercase (same law as name_aliases)."""
    nfd = unicodedata.normalize("NFD", text)
    return "".join(c for c in nfd if not unicodedata.combining(c)).lower()


def discover_raw(parva):
    """Parvas/<X>_Parva/<x>_parva_pdftotext.txt for a parva number."""
    roman = {1: "adi", 2: "sabha", 3: "vana"}
    stem = roman.get(parva)
    if stem is None:
        sys.exit(f"no name stem registered for parva {parva} — extend `roman`")
    hits = sorted((ROOT / "Parvas").glob(f"*/{stem}_parva_pdftotext.txt"))
    if not hits:
        sys.exit(f"no *_pdftotext.txt raw for parva {parva} under Parvas/*/ "
                 f"(Sabhā's raw is a known gap — export it first)")
    return hits[0]


def parse_raw(path, parva_no, orphan_lines=None):
    """Return apparatus rows in document order.

    Row kinds: chapter (adhyaya + upaparva + title + intro prose),
    spread (verse-range summary), commentary (verse-range editorial note).
    Prose lines with no start pattern continue the open entry; after a
    chapter title they become that chapter's intro. Truly orphan prose is
    counted, not stored.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    rows = []
    cur = None            # spread/commentary entry being accumulated
    pend_ch = None        # chapter row waiting for its intro prose
    upaparva = None
    title_open = None     # chapter title accumulating wrapped lines
    orphans = []
    expect_titled = False  # after COMMENTARY banner: titled entries may follow
    last_verse = None      # (parva, adhyaya, verse) of last VERSE_BLOCK seen
    last_banner_adh = None

    def flush():
        nonlocal cur
        if cur is not None:
            cur["text"] = re.sub(r"\s+", " ", cur["text"]).strip()
            if cur["text"]:
                rows.append(cur)
            cur = None

    def close_chapter():
        nonlocal pend_ch
        if pend_ch is not None:
            pend_ch["text"] = re.sub(r"\s+", " ", pend_ch["text"]).strip()
            rows.append(pend_ch)
            pend_ch = None

    for lineno, ln in enumerate(lines, 1):
        s = ln.strip()
        if PAGE_NO.match(s) or not s:
            continue
        m = CHAPTER_BANNER.match(s)
        if m:
            flush()
            close_chapter()
            upaparva, _adh = m.group(1), int(m.group(2))
            last_banner_adh = _adh
            expect_titled = False
            title_open = None
            continue
        m = CHAPTER_TITLE.match(s)
        if m:
            flush()
            close_chapter()
            title_open = [int(m.group(1)), m.group(2)]
            if title_open[1].rstrip().endswith(")"):
                pend_ch = _open_chapter(parva_no, upaparva, title_open)
                title_open = None
            continue
        if title_open is not None:  # wrapped title continuation
            title_open[1] += " " + s
            if s.endswith(")"):
                pend_ch = _open_chapter(parva_no, upaparva, title_open)
                title_open = None
            continue
        if COMMENT_BANNER.match(s):
            flush()
            expect_titled = True
            continue
        m = SPREAD_SUMMARY.match(s)
        if m:
            flush()
            close_chapter()
            expect_titled = False
            cur = {"parva": int(m.group(3)), "kind": "spread",
                   "adhyaya": int(m.group(4)), "verse_lo": int(m.group(5)),
                   "verse_hi": int(m.group(6) or m.group(5)),
                   "upaparva": upaparva,
                   "title": f"Spread {m.group(2)}", "text": m.group(7)}
            continue
        m = COMMENTARY.match(s)
        if m:
            flush()
            close_chapter()
            cur = {"parva": int(m.group(1)), "kind": "commentary",
                   "adhyaya": int(m.group(2)), "verse_lo": int(m.group(3)),
                   "verse_hi": int(m.group(4) or m.group(3)),
                   "upaparva": upaparva,
                   "title": m.group(5), "text": m.group(6)}
            expect_titled = False
            continue
        if VERSE_BLOCK.match(s):
            flush()  # verses terminate any open apparatus entry
            close_chapter()  # chapter whose intro was empty
            expect_titled = False
            km = VERSE_KEY.match(s)
            if km:
                last_verse = (int(km.group(1)), int(km.group(2)), int(km.group(3)))
            continue
        # range-less titled commentary after a COMMENTARY banner (S1 fix):
        # rubric lines (source attributions) are banner meta, consumed;
        # titled prose lines open an entry keyed to the last verse seen.
        if expect_titled and "·" in s and len(s) < 110 and RUBRIC.search(s):
            continue
        m = TITLED_ENTRY.match(s) if expect_titled else None
        if m or (expect_titled and cur is None and pend_ch is None):
            # titled entry (new paragraph), or untitled banner-block prose
            # opening an entry when nothing is currently open
            flush()
            close_chapter()
            if last_verse is not None:
                pv, adh, vlo = last_verse
            else:
                pv, adh, vlo = parva_no, last_banner_adh or 1, 1
            cur = {"parva": pv, "kind": "commentary",
                   "adhyaya": adh, "verse_lo": vlo, "verse_hi": vlo,
                   "upaparva": upaparva,
                   "title": m.group(1) if m else "Untitled commentary",
                   "text": m.group(2) if m else s}
            continue
        if cur is not None:            # wrapped prose continuation
            cur["text"] += " " + s
        elif pend_ch is not None:      # chapter intro prose
            pend_ch["text"] += " " + s
        else:
            orphans.append(s)
            if orphan_lines is not None:
                orphan_lines.append((lineno, s))
    flush()
    close_chapter()
    return rows, orphans


def _open_chapter(parva_no, upaparva, title_open):
    adh, title = title_open
    return {"parva": parva_no, "kind": "chapter", "adhyaya": adh,
            "verse_lo": None, "verse_hi": None, "upaparva": upaparva,
            "title": title.rstrip().rstrip(")"), "text": ""}


def natural_key(r):
    return (r["parva"], r["kind"], r["adhyaya"], r["verse_lo"],
            r["verse_hi"], (r["title"] or "")[:80])


def report(rows, orphans, label):
    by_kind = {}
    for r in rows:
        by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
    print(f"[{label}] rows: {len(rows)}  by kind: {by_kind}  "
          f"orphan prose lines: {len(orphans)}")
    adhs = sorted({r["adhyaya"] for r in rows if r["adhyaya"]})
    if adhs:
        gaps = [a for a in range(adhs[0], adhs[-1] + 1) if a not in set(adhs)]
        print(f"  adhyaya coverage: {adhs[0]}–{adhs[-1]}"
              + (f"  GAPS: {gaps}" if gaps else "  (contiguous)"))
    ups = sorted({r["upaparva"] for r in rows if r["upaparva"]})
    print(f"  upaparvas seen: {len(ups)}: {ups[:12]}")
    for kind in ("chapter", "spread", "commentary"):
        sample = [r for r in rows if r["kind"] == kind][:2]
        for r in sample:
            t = r["text"][:110]
            print(f"  [{kind} {r['parva']}.{r['adhyaya']}.{r['verse_lo']}"
                  f"–{r['verse_hi']}] {r['title']}: {t}…")
    if orphans:
        print(f"  !! orphan prose (no entry header): {orphans[:2]}")


DEFAULT_BASELINE = ROOT / "doc" / "apparatus_baseline.json"


def check_gates(rows, parva):
    """S2 completeness gates (check mode). Returns (failures, stats)."""
    failures = []
    by_kind = {}
    for r in rows:
        by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
    stats = {"rows": len(rows), "by_kind": dict(sorted(by_kind.items()))}
    ch_adhs = sorted({r["adhyaya"] for r in rows if r["kind"] == "chapter"})
    if ch_adhs:
        if ch_adhs != list(range(1, max(ch_adhs) + 1)):
            failures.append(f"chapter adhyaya coverage gapped: {ch_adhs[:3]}…{ch_adhs[-3:]}")
        if by_kind.get("chapter", 0) != max(ch_adhs):
            failures.append(
                f"chapter rows {by_kind.get('chapter', 0)} != adhyaya count {max(ch_adhs)}")
    else:
        failures.append("no chapter rows")
    for kind in ("spread", "commentary"):
        if not by_kind.get(kind):
            failures.append(f"kind {kind}: 0 rows")
    bad_ranges = sum(1 for r in rows
                     if r["verse_lo"] is not None and r["verse_hi"] is not None
                     and r["verse_lo"] > r["verse_hi"])
    if bad_ranges:
        failures.append(f"{bad_ranges} row(s) with verse_lo > verse_hi")
    # granite NULL census (skip silently when the DB is locked/absent)
    try:
        con = duckdb.connect(str(KATHA_DB), read_only=True)
        try:
            if table_exists(con, "apparatus"):
                n = con.execute(
                    "SELECT count(*) FROM apparatus WHERE parva = ? "
                    f"AND {COLUMN_GRANITE} IS NULL", [parva]).fetchone()[0]
                stats["granite_null"] = n
                if n:
                    failures.append(f"embedding_granite NULL count = {n}")
        finally:
            con.close()
    except Exception:
        stats["granite_null"] = "skipped (db locked/absent)"
    # baseline regression (kind counts must not decrease)
    if DEFAULT_BASELINE.exists():
        import json as _json
        base = _json.loads(DEFAULT_BASELINE.read_text()).get(str(parva), {})
        for kind, n in base.get("by_kind", {}).items():
            if by_kind.get(kind, 0) < n:
                failures.append(
                    f"baseline regression {kind}: {n}→{by_kind.get(kind, 0)}")
    return failures, stats


def table_exists(con, name):
    return bool(con.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?",
        [name]).fetchone()[0])


def ensure_granite_column(con):
    """Add the granite column to an existing apparatus table (no rewrite)."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(apparatus)").fetchall()}
    if COLUMN_GRANITE not in cols:
        con.execute(
            f"ALTER TABLE apparatus ADD COLUMN {COLUMN_GRANITE} "
            f"FLOAT[{DIM_GRANITE}]")
    if COLUMN_WHITE not in cols:
        con.execute(
            f"ALTER TABLE apparatus ADD COLUMN {COLUMN_WHITE} "
            f"FLOAT[{DIM_WHITE}]")
    return cols


def apply_rows(rows):
    """Per-parva REPLACE: this parva's rows are deleted and re-inserted
    (granite embeddings carried by natural key); other parvas' rows are
    untouched.
    ids are table-global and never reused (next_id = MAX(id)+1 before the
    delete) so surviving rows' ids stay stable for embed_rows.
    """
    con = duckdb.connect(str(KATHA_DB))  # refuses if another writer holds it
    try:
        parva = rows[0]["parva"]
        con.execute("BEGIN TRANSACTION")
        old = {}
        old_white = {}
        if table_exists(con, "apparatus"):
            cols_before = ensure_granite_column(con)
            has_white = COLUMN_WHITE in cols_before
            for r in con.execute(
                    "SELECT parva, kind, adhyaya, verse_lo, verse_hi, title,"
                    " text, embedding_granite, "
                    + (COLUMN_WHITE if has_white else "NULL") +
                    " FROM apparatus"
            ).fetchall():
                key = natural_key({"parva": r[0], "kind": r[1], "adhyaya": r[2],
                                   "verse_lo": r[3], "verse_hi": r[4],
                                   "title": r[5]})
                old[key] = r[7]
                old_white[key] = r[8]
            next_id = con.execute(
                "SELECT COALESCE(MAX(id) + 1, 0) FROM apparatus").fetchone()[0]
            con.execute("DELETE FROM apparatus WHERE parva = ?", [parva])
        else:
            con.execute(
                "CREATE TABLE apparatus (parva INTEGER, kind VARCHAR,"
                " adhyaya INTEGER, verse_lo INTEGER, verse_hi INTEGER,"
                " upaparva VARCHAR, title VARCHAR, text VARCHAR,"
                f" embedding_granite FLOAT[{DIM_GRANITE}],"
                f" embedding_white FLOAT[{DIM_WHITE}], id INTEGER)")
            next_id = 0
        carried = 0
        for i, r in enumerate(rows):
            emb_granite = old.get(natural_key(r))
            emb_white = old_white.get(natural_key(r))
            if emb_granite is not None:
                carried += 1
            con.execute(
                "INSERT INTO apparatus (parva, kind, adhyaya, verse_lo,"
                " verse_hi, upaparva, title, text,"
                " embedding_granite, embedding_white, id)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [r["parva"], r["kind"], r["adhyaya"], r["verse_lo"],
                 r["verse_hi"], r["upaparva"], r["title"], r["text"],
                 emb_granite, emb_white, next_id + i])
        con.execute("COMMIT")
        total = con.execute("SELECT COUNT(*) FROM apparatus").fetchone()[0]
        todo_granite = con.execute(
            "SELECT COUNT(*) FROM apparatus WHERE embedding_granite IS NULL"
        ).fetchone()[0]
        print(f"apply: {total} rows ({carried} granite embeddings carried "
              f"over); {todo_granite} await granite")
    finally:
        con.close()


def embed_rows(port, batch, timeout, char_budget=16000, concurrency=1,
               dim=DIM_GRANITE, parva=None):
    """Length-aware packing: rows sorted longest-first, batches packed to a
    char budget (~5.3k tokens) so no POST exceeds the timeout. `batch` is
    the per-request row cap; `concurrency` is the number of POSTs in flight
    against the shared llama-server (DB writes stay single-threaded).
    Granite is the only apparatus model (operator ruling 2026-12-08); the
    legacy bge `embedding` column was dropped, so there is no column choice.
    `parva` (when given) scopes the NULL scan to one parva, so the operator's
    chosen order Sabha → Vana → Adi is respected.

    Updates key on the STABLE id column, never on rowid: DuckDB rowids are
    unstable across UPDATE (internally delete+append) and CHECKPOINT
    compaction, so a rowid snapshot goes stale mid-run and later UPDATEs
    silently match zero rows (2026-12-07 Sabha + 2026-12-08 apparatus
    both claimed done while a low-rowid block stayed NULL). Progress is
    counted from the store, not from attempts, and the run ends with a
    census.
    """
    url = f"http://127.0.0.1:{port}/v1/embeddings"
    con = duckdb.connect(str(KATHA_DB))
    try:
        ensure_granite_column(con)
        psql = " AND parva = ?" if parva else ""
        pparams = [parva] if parva else []
        total = con.execute("SELECT COUNT(*) FROM apparatus").fetchone()[0]
        todo_rows = con.execute(
            "SELECT id, length(text) FROM apparatus"
            f" WHERE {COLUMN_GRANITE} IS NULL{psql} ORDER BY length(text) DESC",
            pparams,
        ).fetchall()
        todo = len(todo_rows)
        print(f"embed: {todo}/{total} rows on {url} "
              f"(batch ≤{batch} rows, ≤{char_budget} chars, timeout {timeout}s)",
              flush=True)
        # pack longest-first into char-budgeted batches (stable order)
        packs, cur, cur_chars = [], [], 0
        for rid, ln in todo_rows:
            if cur and (len(cur) >= batch or cur_chars + ln > char_budget):
                packs.append(cur)
                cur, cur_chars = [], 0
            cur.append(rid)
            cur_chars += ln
        if cur:
            packs.append(cur)

        def null_count():
            return con.execute(
                f"SELECT COUNT(*) FROM apparatus WHERE {COLUMN_GRANITE} IS NULL{psql}",
                pparams,
            ).fetchone()[0]

        def fetch(ids):
            marks = ",".join("?" for _ in ids)
            return con.execute(
                f"SELECT id, text FROM apparatus WHERE id IN ({marks})"
                f" AND {COLUMN_GRANITE} IS NULL{psql} ORDER BY length(text) DESC",
                ids + pparams,
            ).fetchall()

        def post(rows):
            # one Session per worker: requests.Session is not thread-safe
            session = requests.Session()
            session.trust_env = False
            texts = [r[1] for r in rows]
            try:
                for attempt in range(RETRIES):
                    try:
                        resp = session.post(url, json={"input": texts},
                                            timeout=timeout)
                        resp.raise_for_status()
                        vecs = [d["embedding"] for d in resp.json()["data"]]
                        if vecs and len(vecs[0]) != dim:
                            raise RuntimeError(
                                f"model dim {len(vecs[0])} != {dim} for "
                                f"column {COLUMN_GRANITE} on {url}")
                        return vecs
                    except (requests.RequestException, ValueError, KeyError) as e:
                        if attempt == RETRIES - 1:
                            raise RuntimeError(f"embed retries exhausted: {e}")
                        time.sleep(2 * (attempt + 1))
                        print(f"  retry {attempt + 1}/{RETRIES} ({e})",
                              flush=True)
            finally:
                session.close()

        done, misses = 0, 0
        t0 = time.time()
        print(f"  [{time.strftime('%H:%M:%S')}] embed start: {todo} rows", flush=True)
        # write-through cache (findata embed_cache doctrine): lookups on the
        # main thread, stores on the main thread only (duckdb con is not
        # thread-safe); the pool never touches the cache
        import embed_cache as _ec
        cache = _ec.connect(_ec.CACHE_DB)
        cache_model = _ec.model_label(COLUMN_GRANITE)
        cache_label = f"apparatus:{COLUMN_GRANITE}"
        checkpoint_windows = max(1, CHECKPOINT_EVERY // concurrency)
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            for start in range(0, len(packs), concurrency):
                t_w = time.time()
                window = packs[start:start + concurrency]
                fetched = [(ids, fetch(ids)) for ids in window]
                # cache pass (main thread): serve hits from the cache, post
                # only misses; the pool never touches the cache
                pending = []
                for ids, rows in fetched:
                    shas = [_ec.text_sha(r[1]) for r in rows]
                    have = _ec.lookup(cache, set(shas), cache_model)
                    miss_rows = [r for r, s in zip(rows, shas) if s not in have]
                    pending.append((rows, shas, have, miss_rows,
                                    pool.submit(post, miss_rows) if miss_rows else None))
                con.execute("BEGIN TRANSACTION")
                for rows, shas, have, miss_rows, future in pending:
                    if future is not None:
                        vecs = future.result()
                        miss_shas = [s for s in shas if s not in have]
                        fresh = [(s, v) for s, v in zip(miss_shas, vecs)]
                        _ec.store(cache, fresh, cache_model, source=cache_label)
                        have.update(fresh)
                    con.executemany(
                        f"UPDATE apparatus SET {COLUMN_GRANITE} = ? WHERE id = ?",
                        [(have[s], r[0]) for r, s in zip(rows, shas)])
                con.execute("COMMIT")
                nulled = null_count()
                done_before = done
                done = todo - nulled
                misses += sum(len(rows) for rows, *_ in pending) - (done - done_before)
                window_no = start // concurrency + 1
                if misses and window_no % 5 == 0:
                    print(f"  WARN {misses} unmatched rows so far", flush=True)
                if window_no % checkpoint_windows == 0:
                    con.execute("CHECKPOINT")
                if window_no % 5 == 0 or done == todo:
                    rate = done / max(time.time() - t0, 1)
                    eta = (todo - done) / max(rate, 0.01)
                    print(f"  [{time.strftime('%H:%M:%S')}] {done}/{todo} rows embedded, "
                          f"window in {time.time() - t_w:.1f}s "
                          f"({rate:.1f} rows/s, ETA {int(eta/60)} min)", flush=True)
        print(f"  [{time.strftime('%H:%M:%S')}] embed end in {time.time() - t0:.1f}s",
              flush=True)
        leftover = null_count()
        if leftover:
            print(f"embed: INCOMPLETE — {leftover} rows still NULL; sample:",
                  flush=True)
            for r in con.execute(
                "SELECT parva, kind, adhyaya, verse_lo, title FROM apparatus"
                f" WHERE {COLUMN_GRANITE} IS NULL{psql} LIMIT 5",
                pparams,
            ).fetchall():
                print(f"  {r}", flush=True)
        else:
            print("embed: done, census verified 0 NULL", flush=True)
    finally:
        con.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--parva", type=int, default=1, help="parva number")
    ap.add_argument("--source", type=Path, default=None,
                    help="explicit raw pdftotext path (overrides discovery)")
    ap.add_argument("--apply", action="store_true",
                    help="write the parsed rows into katha.duckdb")
    ap.add_argument("--embed", action="store_true",
                    help="embed rows missing embeddings")
    ap.add_argument("--port", type=int, default=8735)
    ap.add_argument("--batch", type=int, default=BATCH)
    ap.add_argument("--timeout", type=int, default=300,
                    help="per-POST timeout seconds (long texts need headroom)")
    ap.add_argument("--concurrency", type=int, default=1,
                    help="POSTs in flight to the shared server (DB stays single-writer)")
    ap.add_argument("--update-baseline", action="store_true",
                    help="record current kind counts as the regression baseline")
    args = ap.parse_args()

    raw = args.source or discover_raw(args.parva)
    rows, orphans = parse_raw(raw, args.parva)
    report(rows, orphans, raw.name)
    if args.apply:
        apply_rows(rows)
    if args.embed:
        embed_rows(args.port, args.batch, args.timeout,
                   concurrency=args.concurrency, parva=args.parva)
    if args.update_baseline:
        import json as _json
        _, stats = check_gates(rows, args.parva)
        base = {}
        if DEFAULT_BASELINE.exists():
            base = _json.loads(DEFAULT_BASELINE.read_text())
        base[str(args.parva)] = stats
        DEFAULT_BASELINE.write_text(_json.dumps(base, ensure_ascii=False, indent=1) + "\n")
        print(f"baseline written: {DEFAULT_BASELINE.relative_to(ROOT)} parva {args.parva}: {stats}")
    if not args.apply and not args.embed:
        failures, stats = check_gates(rows, args.parva)
        print("check mode: no writes (pass --apply / --embed)")
        print(f"  gates: rows={stats['rows']} by_kind={stats['by_kind']} "
              f"granite_null={stats.get('granite_null')}")
        if failures:
            for f in failures:
                print(f"  ✗ {f}")
            print(f"✗ apparatus gates failed for parva {args.parva}.", file=sys.stderr)
            sys.exit(1)
        print("✓ apparatus gates passed.")


if __name__ == "__main__":
    main()
