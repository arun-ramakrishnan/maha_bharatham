#!/usr/bin/env python3
"""Evict DEAD rows from the shared embed cache (sanathanam local emb).

The embed cache (Parvas/database/embed_cache.duckdb -> embed_cache, keyed
(text_sha, model)) is append-only by nature, so superseded story sections,
taken-down shloka texts and trial leftovers sit next to live rows forever.

Eviction is SAFE BY CONSTRUCTION -- the cache is a pure function of
(text, model); deleting a row can only cost a re-embed, never correctness.
The file does not shrink on DELETE (DuckDB reclaims pages lazily); a
CHECKPOINT merges the WAL so deletion is reflected on disk.

This repo's embed basis is SIMPLE (unlike findata's composed bases):
every consumer embeds its stored text verbatim, so the reference recipe
is identity on the stored column and no basis drift can exist.

    shloka:   text = english + "\\n" + sanskrit (embed_alt._texts)
    katha:    text = sections.text             (katha_fresh sectionize)

NO routine seed mode (findata parity): day-to-day, the cache is
populated ORGANICALLY by the indexers' write-through (katha_fresh,
embed_alt, apparatus_fresh).  `--seed` exists ONLY as a one-time
migration that captures vectors which predate the cache and live inline
in the stores (shlokas/shloka_chunks/apparatus/sections columns) —
findata never needed it because its cache has been the vector store of
record since day one.  Run it once when a new inline cohort appears;
inline columns stay the source of truth and are never modified.

Two guard rails, both fail-safe (mirroring findata's embed-gc):
- Only embed_cache is touched.
- A missing/unreadable reference index ABORTS (a half-visible live set
  would delete live rows); a source whose active-model coverage is below
  the proven-slice share is UNVERIFIED and never deleted.
- Rows of a NON-active model are RETAINED (rollback insurance): each
  shloka cohort's stamp is its *_column meta; katha is bge-m3-q8.

Chain (make embed-gc):
  report   -- print live/dead/retained + exit 1 when dead rows exist
  APPLY=1  -- delete dead active-model rows + CHECKPOINT, exit 0
  retire   -- explicit --retire-model (refused for active stamps)
"""
import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import embed_cache as ec  # noqa: E402

CACHE_DB = ec.CACHE_DB
MIN_COVERAGE = 0.25
MIN_GATE_ROWS = 200


def _open_ro(path):
    """Read-only open with a bounded lock queue (findata's survey
    behaviour): report paths wait out a rebuild rather than die; the
    raise after the budget keeps the fail-safe refusal."""
    import time

    last = None
    for delay in (0, 2, 5, 10, 20, 40, 60, 60):
        if delay:
            time.sleep(delay)
        try:
            return duckdb.connect(str(path), read_only=True)
        except duckdb.IOException as exc:
            last = exc
    raise RuntimeError(f"reference index busy ({path}): {last} — refusing to GC")


def _emb_texts(rows):
    return [((r[0] or "") + "\n" + (r[1] or "")).strip() for r in rows]


def _chunk_texts(rows):
    return [r[0] or "" for r in rows]


def _doc_refs():
    """doc leg (doc_index.duckdb) — OPTIONAL cohort.

    The doc index is lexical-only today: doc_index has no embedding
    column at all (fresh.py/doc_query.py semantic mode lights up only
    when the column exists).  So the doc ref ABSTAINS (returns no refs)
    rather than aborting.  When an embedding column lands, one ref per
    column appears automatically.  A missing *store file* still aborts
    via _read_refs' exists() check in _all_refs' join — no: abstention
    here is safe because doc rows can never have entered the cache
    (nothing has ever embedded doc lines).
    """
    import parva_io

    doc_db = parva_io.ROOT / "Parvas" / "database" / "doc_index.duckdb"
    if not doc_db.exists():
        return []
    con = _open_ro(doc_db)
    try:
        has_table = "doc_index" in {
            r[0] for r in con.execute(
                "SELECT table_name FROM information_schema.tables"
            ).fetchall()
        }
        cols = (
            {r[0] for r in con.execute("DESCRIBE doc_index").fetchall()}
            if has_table else set()
        )
    finally:
        con.close()
    out = []
    for col, model in ec.MODEL_BY_COLUMN.items():
        if col in cols:
            out.append(Ref(
                f"doc:{col}",
                doc_db,
                f"SELECT line_text FROM doc_index WHERE {col} IS NOT NULL",
                stamp_sql=None,
                active_model=model,
                text_fn=lambda rows: [r[0] or "" for r in rows],
            ))
    return out


def _shloka_refs():
    """Live shloka cohorts: one Ref per registered parva column present
    in the store.  A locked store raises (via _open_ro) — NEVER silently
    drop refs, that would mark live shloka rows dead."""
    import parva_io

    shlokas_db = parva_io.SHLOKAS_DB
    refs = []
    con = None
    try:
        con = _open_ro(shlokas_db)
        cols = {r[0] for r in con.execute("DESCRIBE shlokas").fetchall()}
        # stamp: per-column meta lives in shlokas_meta created by
        # embed_alt (key='<column>_model'); fall back to the column.
        has_meta = "shlokas_meta" in {
            r[0] for r in con.execute(
                "SELECT table_name FROM duckdb_tables() WHERE NOT internal"
            ).fetchall()
        }
        for col, model in ec.MODEL_BY_COLUMN.items():
            if col in cols:
                stamp_sql = None
                if has_meta:
                    stamp_sql = (
                        "SELECT value FROM shlokas_meta "
                        f"WHERE key = '{col}_model'"
                    )
                refs.append(
                    Ref(
                        f"shloka:{col.removeprefix('embedding') or 'bge'}",
                        shlokas_db,
                        f"SELECT english, sanskrit FROM shlokas "
                        f"WHERE {col} IS NOT NULL",
                        stamp_sql=stamp_sql,
                        active_model=model,
                        text_fn=_emb_texts,
                        vec_sql=f"SELECT english, sanskrit, {col} FROM shlokas "
                                f"WHERE {col} IS NOT NULL",
                    )
                )
                refs.append(
                    Ref(
                        f"chunks:{col.removeprefix('embedding') or 'bge'}",
                        shlokas_db,
                        f'SELECT "text" FROM shloka_chunks WHERE {col} IS NOT NULL',
                        stamp_sql=stamp_sql,
                        active_model=model,
                        text_fn=_chunk_texts,
                        vec_sql=f'SELECT "text", {col} FROM shloka_chunks '
                                f'WHERE {col} IS NOT NULL',
                    )
                )
    finally:
        if con is not None:
            con.close()
    return refs


def _katha_cols(KDB):
    """{table: {col: model}} for embedding columns present, over the
    katha store's tables (sections bge; apparatus granite/whitened)."""
    con = _open_ro(KDB)
    try:
        tables = {
            r[0] for r in con.execute(
                "SELECT table_name FROM information_schema.tables"
            ).fetchall()
        }
        out = {}
        for tbl in tables:
            cols = {r[0] for r in con.execute(f"DESCRIBE {tbl}").fetchall()}
            present = {c: MODELS[c] for c in ec.MODEL_BY_COLUMN if c in cols}
            if present:
                out[tbl] = present
    finally:
        con.close()
    return out


MODELS = dict(ec.MODEL_BY_COLUMN)
MODELS["embedding_white"] = "whitened-bge"

BASE_SQL = {
    "sections": "SELECT text",
    "apparatus": "SELECT text",
}


def _katha_ref():
    """katha-store cohorts: one Ref per embedding column present in any
    table (sections:embedding bge; apparatus:embedding_granite granite
    384-d + embedding_white whitened).  Absent columns abstain."""
    from katha_fresh import KATHA_DB as _KDB

    refs = []
    for tbl, cols in _katha_cols(_KDB).items():
        for col, model in cols.items():
            refs.append(Ref(
                f"{tbl}:{col}",
                _KDB,
                f"{BASE_SQL.get(tbl, 'SELECT text')} FROM {tbl} "
                f"WHERE {col} IS NOT NULL",
                stamp_sql=None,
                active_model=model,
                text_fn=lambda rows: [r[0] or "" for r in rows],
                vec_sql=f"{BASE_SQL.get(tbl, 'SELECT text')}, {col} FROM {tbl} "
                        f"WHERE {col} IS NOT NULL",
            ))
    return refs


@dataclass(frozen=True)
class Ref:
    """One reference index: path + SQL + stamp + basis for hashing."""

    label: str
    path: Path
    sql: str
    stamp_sql: str | None = None
    active_model: str | None = None
    text_fn: Callable[[list], list] = lambda rows: [r[0] or "" for r in rows]
    # backfill recipe: SELECT <text cols...>, <vector col> ... WHERE col
    # IS NOT NULL — same basis as `sql` plus the vector, in fetchmany
    # pages.  None = cohort not seeded (e.g. doc, lexical-only).
    vec_sql: str | None = None


def _all_refs():
    refs = _doc_refs() + _shloka_refs()
    refs.extend(_katha_ref())
    return refs


def _read_refs(refs):
    """Live (text_sha) sets + per-cohort stamps; abort on failure."""
    live, counts, stamps = {}, {}, {}
    for ref in refs:
        if not Path(ref.path).exists():
            raise RuntimeError(
                f"reference index missing: {ref.label} ({ref.path}) — "
                "refusing to GC; a partial reference set would delete live rows"
            )
        try:
            con = _open_ro(ref.path)
            try:
                stamps[ref.label] = (
                    (con.execute(ref.stamp_sql).fetchone() or [None])[0]
                    if ref.stamp_sql
                    else ref.active_model
                )
                rows = con.execute(ref.sql).fetchall()
            finally:
                con.close()
        except Exception as exc:
            raise RuntimeError(
                f"reference index unreadable: {ref.label} ({ref.path}): {exc} "
                "— refusing to GC"
            ) from exc
        counts[ref.label] = len(rows)
        try:
            texts = ref.text_fn(rows)
        except Exception as exc:
            raise RuntimeError(
                f"reference text basis failed for {ref.label} ({exc}) — refusing to GC"
            ) from exc
        live[ref.label] = {ec.text_sha(t) for t in texts if t}
    return live, counts, stamps


def _attribute(sha, model, source, labels_by_model, live):
    """Row disposition: ('label', 'live'|'dead') or ('key', 'retained').

    The stamped source only PREFERS an attribution — it never overrides
    a membership miss (that would hide dead rows forever).  A row is
    live iff its sha is in some same-model cohort's live set; the stamp
    just breaks ties / speeds the common case.  APPLY deletes ONLY
    'dead' rows; foreign-model rows are always retained.
    """
    labels = labels_by_model.get(model)
    if not labels:
        return (source or "?"), "retained"
    order = ([source] if source in labels else []) + [
        c for c in labels if c != source
    ]
    for cand in order:
        if sha in live.get(cand, ()):
            return cand, "live"
    return (source if source in live else labels[0]), "dead"


def _classify(refs):
    """Per-cohort accounting: attribute each cache row to the ref cohort
    whose live (sha) set contains it (model-matched); stamped `source`
    wins when it names a known cohort.  Rows of a model that is no
    cohort's active model are RETAINED (rollback insurance), never
    deleted.  A cohort whose referenced share looks wrong is UNVERIFIED
    and its rows are never deleted."""
    live, counts, stamps = _read_refs(refs)
    con = _open_ro(CACHE_DB)
    try:
        rows = con.execute(
            "SELECT text_sha, model, source FROM embed_cache"
        ).fetchall()
    finally:
        con.close()

    labels_by_model = {}
    for r in refs:
        if r.active_model:
            labels_by_model.setdefault(r.active_model, []).append(r.label)

    by_label = {}
    referenced = {}
    retained = {}
    retained_by_label = {}
    for sha, model, source in rows:
        key, status = _attribute(sha, model, source, labels_by_model, live)
        if status == "retained":
            # foreign model — rollback insurance, never GC-able
            retained[key] = retained.get(key, 0) + 1
            continue
        by_label[key] = by_label.get(key, 0) + 1
        if status == "live":
            referenced[key] = referenced.get(key, 0) + 1

    unverified = {}
    for label, total in by_label.items():
        if label not in live:
            unverified[label] = "no reference cohort claims this source stamp"
            continue
        if total < MIN_GATE_ROWS:
            continue
        share = referenced.get(label, 0) / total
        if share < MIN_COVERAGE:
            unverified[label] = (
                f"only {share:.0%} of its {total} rows are referenced — "
                "reference basis likely drifted; NOT deleting"
            )
    return (
        live,
        counts,
        stamps,
        {
            "rows": rows,
            "by_label": by_label,
            "referenced": referenced,
            "retained": retained,
            "retained_by_label": retained_by_label,
            "unverified": unverified,
            "labels_by_model": labels_by_model,
        },
    )


def survey(refs=None):
    """Report the live/dead split without writing (the --check path)."""
    refs = refs or _all_refs()
    live, counts, stamps, extra = _classify(refs)
    rows = extra["rows"]
    by_label = extra["by_label"]
    referenced = extra["referenced"]
    retained = extra["retained"]
    labels_by_model = extra["labels_by_model"]
    dead_by_label, retained_by_label = {}, {}
    dead = 0
    for sha, model, source in rows:
        key, status = _attribute(sha, model, source, labels_by_model, live)
        if status == "retained":
            retained_by_label[key] = retained_by_label.get(key, 0) + 1
        elif status == "dead":
            dead += 1
            dead_by_label[key] = dead_by_label.get(key, 0) + 1
    return {
        "cache_rows": len(rows),
        "live": len(rows) - dead,
        "dead": dead,
        "retained": sum(retained_by_label.values()),
        "by_label": by_label,
        "dead_by_label": dead_by_label,
        "retained_by_label": retained_by_label,
        "referenced": referenced,
        "unverified": extra["unverified"],
        "stamps": stamps,
        "ref_rows": counts,
        "ref_hashes": {k: len(v) for k, v in live.items()},
        "store_mib": round(CACHE_DB.stat().st_size / 2**20, 1)
        if CACHE_DB.exists() else 0.0,
    }


def gc(apply=False, refs=None):
    """Delete dead ACTIVE-model cache rows (+ CHECKPOINT) when apply."""
    refs = refs or _all_refs()
    out = survey(refs)
    if not apply:
        return out
    live, _counts, stamps, extra = _classify(refs)
    labels_by_model = extra["labels_by_model"]
    con = ec.connect(CACHE_DB)
    try:
        rows = con.execute(
            "SELECT text_sha, model, source FROM embed_cache"
        ).fetchall()
        dead_ids = []
        for sha, model, source in rows:
            key, status = _attribute(sha, model, source, labels_by_model, live)
            if status != "dead":
                continue  # live or foreign-model-retained — never deleted
            if key in extra["unverified"]:
                continue  # cohort basis unproven — never deleted
            dead_ids.append((sha, model))
        if dead_ids:
            con.executemany(
                "DELETE FROM embed_cache WHERE text_sha = ? AND model = ?",
                dead_ids,
            )
        con.execute("CHECKPOINT")
        deleted = len(dead_ids)
    except duckdb.Error as exc:
        raise RuntimeError(
            f"cache store busy ({exc}) — do not GC while an embed rebuild runs"
        ) from exc
    finally:
        con.close()
    out["deleted"] = deleted
    out["store_mib_after"] = round(CACHE_DB.stat().st_size / 2**20, 1)
    return out


def retire(model, apply=False, refs=None):
    """Explicitly delete ONE model's rows — refused if it is an ACTIVE
    stamp of any cohort (that is live data, not rollback rows)."""
    refs = refs or _all_refs()
    _live, _counts, stamps = _read_refs(refs)
    active = [label for label, st in stamps.items() if st == model]
    if active:
        raise RuntimeError(
            f"{model!r} is the ACTIVE stamp of {active} — refusing to retire "
            "live rows; switch the surface first or retire a foreign model"
        )
    con = _open_ro(CACHE_DB)
    try:
        n = con.execute(
            "SELECT COUNT(*) FROM embed_cache WHERE model = ?", [model]
        ).fetchone()[0]
    finally:
        con.close()
    out = {"retire_model": model, "would_delete": n, "total": n}
    if not apply:
        return out
    con = ec.connect(CACHE_DB)
    try:
        deleted = con.execute(
            "DELETE FROM embed_cache WHERE model = ?", [model]
        ).rowcount or 0
        con.execute("CHECKPOINT")
    except duckdb.Error as exc:
        raise RuntimeError(
            f"cache store busy ({exc}) — do not retire while a rebuild runs"
        ) from exc
    finally:
        con.close()
    out["deleted"] = deleted
    out["store_mib_after"] = round(CACHE_DB.stat().st_size / 2**20, 1)
    return out


def summary(out):
    lines = [
        f"embed_cache: {out['cache_rows']} rows / {out['store_mib']} MiB "
        f"— live {out['live']}, DEAD {out['dead']}"
        + (f", retained {out.get('retained', 0)} (other-model rollback)"
           if out.get("retained") else "")
    ]
    by_label = out.get("by_label", {})
    for label, n in sorted(by_label.items(), key=lambda kv: (-kv[1], kv[0])):
        d = out["dead_by_label"].get(label, 0)
        ref = out.get("referenced", {}).get(label, 0)
        r = out.get("retained_by_label", {}).get(label, 0)
        extra = f"  retained {r:>7}" if r else ""
        lines.append(
            f"  {label:30} {n:>7} rows  referenced {ref:>7}  dead {d:>7}{extra}")
    for label, why in sorted(out.get("unverified", {}).items()):
        if label not in by_label:
            lines.append(f"  {label:30} UNVERIFIED — {why}")
    lines.append("  reference rows: " + ", ".join(f"{k} {v}" for k, v in out["ref_rows"].items()))
    lines.append("  distinct hashes: " + ", ".join(f"{k} {v}" for k, v in out.get("ref_hashes", {}).items()))
    if out.get("deleted") is not None:
        lines.append(f"  deleted {out['deleted']} rows; store now {out['store_mib_after']} MiB")
    if out.get("retire_model"):
        lines.append(f"  retire {out['retire_model']!r}: {out.get('deleted', out['total'])} rows")
    return "\n".join(lines)


def _vec_row_text(row):
    """Text basis for a vec_sql row — must EXACTLY match the text the
    consumer embedded, or the sha (and thus the cache key) is wrong.
    Shapes: (text, vec) → row[0]; (english, sanskrit, vec) → e + "\\n" + s."""
    if len(row) == 3:
        return ((row[0] or "") + "\n" + (row[1] or "")).strip()
    return row[0] or ""


def seed(refs=None):
    """ONE-TIME migration: capture inline cohort vectors (which predate
    the cache) into embed_cache.  Idempotent content-hash upserts; the
    inline columns are read read-only and are never modified.  After the
    first run, only NEW rows reach the cache — via the indexers'
    write-through — exactly like findata, where the cache has held every
    vector from day one."""
    refs = refs if refs is not None else _all_refs()
    total = 0
    cache = ec.connect(CACHE_DB)
    for ref in refs:
        if not ref.vec_sql:
            continue  # e.g. doc cohort abstains (no embedding column)
        con = _open_ro(ref.path)
        added = 0
        try:
            cur = con.execute(ref.vec_sql)
            while True:
                rows = cur.fetchmany(2000)
                if not rows:
                    break
                items = [(ec.text_sha(_vec_row_text(r)), r[-1]) for r in rows]
                ec.store(cache, items, ref.active_model, source=ref.label)
                added += len(rows)
        finally:
            con.close()
        print(f"seeded {ref.label}: {added}", flush=True)
        total += added
    cache.close()
    return total


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--apply", action="store_true",
                   help="delete dead rows + CHECKPOINT (default: report, exit 1 if dead)")
    p.add_argument("--seed", action="store_true",
                   help="ONE-TIME migration: capture inline cohort vectors "
                        "that predate the cache (idempotent; new rows enter "
                        "via indexer write-through only)")
    p.add_argument("--retire-model", metavar="MODEL",
                   help="delete ONE (non-active) model's rows explicitly; "
                        "refused for active stamps. Dry-run unless --apply.")
    args = p.parse_args(argv)
    try:
        if args.seed:
            n = seed()
            print(f"embed-gc --seed: {n} vectors ensured in cache")
            return 0
        if args.retire_model:
            out = retire(args.retire_model, args.apply)
            print(summary({**out, "cache_rows": out["total"], "live": 0,
                           "dead": 0, "store_mib": 0.0, "by_model": {},
                           "dead_by_model": {}, "referenced_by_model": {},
                           "retained_by_model": {}, "unverified": {},
                           "ref_rows": {}, "ref_hashes": {}}))
            return 0 if args.apply else (1 if out["total"] else 0)
        out = gc(apply=args.apply)
    except RuntimeError as exc:
        print(f"embed-gc: {exc}", file=sys.stderr)
        return 2
    print(summary(out))
    if args.apply:
        return 0
    return 1 if out["dead"] else 0


if __name__ == "__main__":
    sys.exit(main())
