---
title: "Shloka store quality — missing Sanskrit, BORI/page metadata, Vana chunks, invariant gate"
status: executed
filed: "2026-12-19"
area: "Parvas/database/shlokas.duckdb, helpers/ingest_check.py, helpers/sana_fresh.py"
slices:
  - id: S1
    title: "Recover the 73 missing Sanskrit cells (22 Adi, 51 Vana)"
    status: executed
  - id: S2
    title: "Audit English cell noise: colophon tails and short-cell candidates"
    status: executed
  - id: S3
    title: "Backfill or retire bori_ce and page metadata columns"
    status: executed
  - id: S4
    title: "Complete shloka_chunks for Vana Parva and verify chunk embeddings"
    status: executed
  - id: S5
    title: "Add a store invariant gate and wire it into validation"
    status: executed
  - id: S6
    title: "Refresh derived freshness state and re-baseline eval/docs"
    status: executed
---

# Shloka store quality — recovered text, metadata, Vana chunks, invariant gate

**Date:** 2026-12-19 · **Status:** EXECUTED · **Priority:** high ·
**Area:** `Parvas/database/shlokas.duckdb`, `helpers/ingest_check.py`,
`helpers/sana_fresh.py`, `helpers/embed_verses.py`

## Evidence snapshot (2026-12-19)

- `shlokas`: 27,555 rows — 10,961 Adi, 4,383 Sabha, 12,211 Vana.
  No duplicate `(parva, adhyaya, verse)` keys; adhyaya ranges and verse
  numbering are contiguous; all `embedding` and `english_folded` cells
  are populated.
- `sanskrit` missing: 22 Adi + 51 Vana = 73 rows.
- `bori_ce`: blank on all 27,555 rows; `page`: NULL on all 27,555 rows,
  although both columns are present in the schema and documented in
  `doc/design/ARCHITECTURE.md`.
- `shloka_chunks`: 16,928 rows, covering only parva 1 (12,192) and
  parva 2 (4,736). Vana has 0 chunk rows. Chunk embeddings are populated
  only in the bge column; `embedding_granite` and `embedding_gemma` are
  NULL on every chunk row.
- `ingest_check --check`: no regressions against baseline, but reports
  Adi `null=22`, `fragment=29`, `marker_lost=21`, `dup_groups=8`;
  Sabha `fragment=2`, `no_context=1`; Vana `null=51`,
  `marker_lost=46`, `marker_present=5`, `no_context=1`.
- English candidates: 33 rows contain a `Thus ends` tail; 2,045 rows are
  shorter than 120 characters (747 Adi / 245 Sabha / 1,053 Vana;
  many may be genuine short dialogue lines).
- `fresh.py --check`: `sana STALE` (content hash differs from stamp;
  embeddings cover all rows, so `sana_fresh --apply` restamps).

## S1 — Recover missing Sanskrit cells

1. Export the 73 NULL-Sanskrit keys (`parva`, `adhyaya`, `verse`).
2. Recover each from the raw OCR/PDF page using marker-sequence logic
   and page/preceding-verse anchoring; never invent Devanagari.
3. Compare against the corresponding English cell and neighbouring
   store cells; record per-row provenance and any printed glyph readings.
4. Update the row, re-check `sanskrit`, and upsert the relevant
   `shloka_chunks` text (or mark chunk rebuild needed).
5. Re-run `ingest_check --parva 0 --check`; update the baseline only
   after the null count is 0 and gloss mismatches stay 0.

**Done when:** Adi/Vana `sanskrit` null count = 0; `ingest_check` clean;
no regression in chunk counts; backup + repair log recorded.

## S2 — Audit English cell noise

1. Classify all 33 `Thus ends` rows: legitimate translation text versus
   ingestion colophon/boilerplate; trim or fix only the latter.
2. Sample the 2,045 short-English rows against source pages; distinguish
   real short verses/dialogue from truncation. Repair confirmed
   truncations and record false positives.
3. Add a report-only short-cell list and a strict `Thus ends` rule to
   `ingest_check` (or a new store checker) so future ingestion drift
   fails visibly.

**Done when:** every flagged row has a recorded disposition; repaired
rows re-embedded; no unexplained truncations remain.

## S3 — Decide and implement `bori_ce` and `page` metadata

1. Census OCR chunk apparatus for BORI CE references (`[BORI CE
   p.a.v]` tags and unit mappings) and page numbers for existing rows.
2. If extraction is reliable, define a deterministic backfill keyed by
   `(parva, adhyaya, verse)`, preserving raw OCR tags and handling
   verse-range mappings; populate `bori_ce` and `page`.
3. If the columns are intentionally unused, record that decision in the
   schema docs and either drop them or mark them deprecated in
   `ARCHITECTURE.md` / queries so they are not read as a promise.
4. Add coverage assertions: either expected non-null rates or an explicit
   "intentionally empty" test.

**Done when:** documented policy exists; data either backfilled and
spot-checked or columns clearly retired; exact lookup/status output
matches the policy.

**Executed (2026-12-19):** `page` backfilled on 27,555/27,555 rows from
OCR marker pages; `bori_ce` backfilled best-effort (6,956 rows) then
retired by operator decision (all values nulled, `ARCHITECTURE.md` §2
marks it RETIRED, `store_check` hard-fails non-empty values). Log:
`doc/improvements/store_metadata_backfill_20261219.json`.

## S4 — Complete `shloka_chunks` for Vana

1. Reuse the existing chunking method from `helpers/` on Vana's 12,211
   verses; match the existing `shloka_chunks` schema and keep chunk order
   stable (`chunk_no` per verse).
2. Embed chunks on the existing bge backend; verify count and non-null
   coverage. Decide whether granite/gemma columns are needed or should
   be documented as optional/unused.
3. Run `sana_query` chunk smoke tests against Vana (e.g. a few golden
   passages) and the Sabhi/Adi chunk regression checks; confirm no
   queries break when chunk leg auto-detects the table.
4. Add a chunk coverage invariant (chunk rows > 0 for every parva
   with verses >= threshold) to the store check.

**Done when:** Vana has complete chunk coverage, embedding nulls = 0 on
the serving column, smoke queries work, and the invariant is gated.

**Status (2026-12-20):** EXECUTED. `helpers/chunk_shlokas.py --parva 3
--column embedding` completed: 12,211 verses -> 12,301 chunk rows,
0 NULL serving embeddings. `store_check` now reports Vana chunk coverage
without the S4 warning; Vana chunk smoke query works. S6 remains open.

## S5 — Store invariant gate

Add a `helpers/store_check.py` (or extend `ingest_check.py`) with
explicit checks and stable exit codes:

- unique `(parva, adhyaya, verse)`, `verse_end >= verse`, contiguous
  adhyaya numbering and no gaps in per-adhyaya verse sequences;
- required-field policy for `sanskrit`, `english`, `english_folded`,
  `embedding`, `bori_ce`, `page`;
- non-empty embedding coverage for `shlokas` and `shloka_chunks` serving
  columns; chunk coverage per parva;
- duplicate/boilerplate checks from S2 (report-only vs fail severity);
- baseline drift check (existing `ingest_check`) and `sana_fresh`
  staleness status.

Wire into `make maint-check` and `make validate` (or a documented
`make store-qa` invoked by both); document how to refresh the baseline.

**Done when:** `make store-qa` is green on the repaired store and fails
on deliberate temp-test regressions.

**Executed (2026-12-19):** `helpers/store_check.py` added and wired into
`store-qa` (ingest_check + gloss review + invariant gate); a scratch-copy
broken fixture (NULL embedding + boilerplate) exited 1 while the clean
copy passed.

## S6 — Refresh state and docs

**Executed 2026-12-20:** `fresh.py --check` ALL FRESH after rebuilding the
doc index and restamping git; `make validate` gates green (apparatus,
story-qa, citation 0 errors, judge 242 hashes); golden evals Adi MRR@10
0.718 (25/30), Sabha 0.692 (27/30); Vana chunks completed (12,301 rows).
Archived with the saturation remainder tracked separately in
`pending.md`.


1. Run `sana_fresh --apply` to clear content-hash staleness; re-run
   `fresh.py --check`, `make maint-check`, `sana_query --exact` smoke,
   and both golden evals (`eval_golden.py` for Adi and Sabha).
2. Update `doc/design/ARCHITECTURE.md`, `doc/design/PROJECT_MAP.md` and
   `doc/procedures/apparatus_index.md` references to the store policies.
3. Record the executed slices in `doc/improvements/completed.md` and
   move this proposal to `doc/improvements/archive/tooling/`.
