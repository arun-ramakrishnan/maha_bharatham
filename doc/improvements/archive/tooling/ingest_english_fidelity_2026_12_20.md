---
title: "Ingest English fidelity — join wrapped verse lines and gate store-vs-md saturation"
status: executed
filed: "2026-12-20"
area: "helpers/normalize_verses.py, helpers/ingest_check.py, helpers/render_extract.py, doc/procedures/parva_parse.md"
slices:
  - id: S1
    title: "Lossless multi-line verse English in normalize_verses + regression tests"
    status: executed
  - id: S2
    title: "Per-parva store-vs-md fidelity census and preflight gate"
    status: executed
  - id: S3
    title: "Repair the Vana saturation rows, re-embed, rebuild Vana chunks"
    status: executed
  - id: S4
    title: "Procedure/docs update and closeout"
    status: executed
---

# Ingest English fidelity — join wrapped verse lines and gate saturation

**Date:** 2026-12-20 · **Status:** EXECUTED · **Priority:** high ·
**Area:** `helpers/normalize_verses.py`, `helpers/ingest_check.py`,
`helpers/render_extract.py`, `doc/procedures/parva_parse.md`

## 1. TL;DR

Vana's `english` cells were ingested as only the first printed line of
each verse because `normalize_verses.parse()` keeps the line carrying the
`[P.A.V]` tag and drops continuation lines. The same parser happened to
produce complete cells for Adi/Sabha, so the defect was invisible until a
store-vs-md census. Fix the parser to join continuation lines, add a
per-parva fidelity metric that fails on store-English-is-a-strict-prefix-
of-md, and repair the remaining Vana saturation rows (S2 audit
estimate 10,372; strict census 10,367).

## 2. Motivation

- `render_extract.parse_md()` already joins a verse's full English across
  lines; `normalize_verses.parse()` does not. Two readers of the same md
  disagree, and ingest writes the lossy one.
- The 2026-12-19 S2 English audit repaired only rows shorter than 120
  characters: 934 Vana rows. It explicitly noted that Vana store English is
  a first-line prefix for 11,355 of 12,211 rows; 10,372 of those are longer
  than 120 chars and remain saturated/truncated.
- A one-off `helpers/fix_english_reslice.py` repaired Adi/Sabha after the
  original truncation bug. Vana was ingested later and had no equivalent
  pass; a procedure that depends on a one-off script is not a gate.
- Length is the wrong signal: complete short dialogue tags, lists and
  colophons are legitimate; a shorter cell that is a strict prefix of the
  md full translation is not.

## 3. Evidence snapshot (2026-12-20)

- Store: 27,555 verse rows (Adi 10,961, Sabha 4,383, Vana 12,211);
  `shloka_chunks` 29,229 rows after Vana S4.
- Vana md/store census (S2 audit, still current): 11,355/12,211 Vana store
  English cells are shorter than the md full translation; 934 under-120
  rows were repaired in S2; 10,372 rows >=120 remain strict first-line
  prefixes; 119 Vana short rows are genuine.
- Adi/Sabha audit estimate: Adi 745 genuine short + 2 cosmetic dagger rows;
  Sabha 245 genuine. No comparable saturation backlog.
- `normalize_verses.parse()` stores `ln` (the tagged line) verbatim and has
  no continuation state. `render_extract.parse_md()` appends non-empty,
  non-apparatus, non-Devanagari lines to the current verse.
- `ingest_check` gates `null/fragment/multi_marker/dup_groups` only; there
  is no store-vs-md fidelity metric. `render_extract.preflight()` reuses
  that same census.

## 4. Design

### S1 — lossless multi-line English in ingest

- Refactor `normalize_verses.parse()` into a block accumulator: start a
  block at a `[P.A.V]` tag, append following non-empty lines, flush at the
  next verse tag, `ADHYĀYA` heading, page/image marker, Devanagari line, or
  apparatus/heading stop line.
- Preserve the current row contract: `english` keeps the `**[P.A.V]**`
  prefix and range tags; `bori_ce`/`page` still come from the tagged line.
- Factor the join/stop rules into one shared helper (or make
  `render_extract.parse_md` and ingest use the same function) so the two
  paths cannot drift again.
- Tests: wrapped 2–3 line verse; multi-verse tag; continuation containing a
  `[BORI CE]` ref; page marker between lines; Devanagari apparatus line;
  idempotent re-parse.

### S2 — fidelity census and preflight gate

- Add a per-parva `english_fidelity` census to `ingest_check.py` (reusing
  the shared md join):
  - `md_verses`, `store_verses`, `exact`, `store_prefix_of_md`,
    `md_prefix_of_store`, `divergent`, `missing_md`, `multi_marker`,
    `colophon_mismatch`;
  - strict prefix means the normalized store body is a prefix of the md
    body and md is longer by more than a small tolerance (10 chars).
- Print counts and a capped sample of prefix rows.
- Gate after S3 with `english_prefix = 0` (or a documented allowlist if a
  true source-level continuation is ever found). `render_extract.preflight`
  fails on any regression before rendering; `make store-qa` surfaces it.
- Keep the existing length/short-cell metrics report-only: length is not a
  gate, prefix is.
- Add a fixture with a wrapped md verse and a truncated store row that must
  fail, plus a genuine-short row that must pass.

### S3 — repair Vana saturation

- Dry-run with the new parser over Vana: classify the 10,372 rows as full
  replacements vs ambiguous/multi-marker; write a JSON report.
- Backup all stores (`backup_stores --verify`) while workers are idle.
- In batches, update only rows where md evidence is longer and the store is
  a strict prefix: `english` = old `**[P.A.V]**` prefix + md full body;
  regenerate `english_folded`; NULL the `embedding` for changed rows.
- Re-embed changed verses on the bge backend; rebuild `shloka_chunks` for
  Vana (chunk layout changes), verify 0 NULL serving embeddings.
- Re-run `store_check`, ingest fidelity census, Adi/Sabha golden evals
  (no regression), and Vana chunk/verse smoke queries.
- Record the repair log under `doc/improvements/` and leave genuinely short
  or ambiguous cells untouched with dispositions.

### S4 — procedure and closeout

- Update `doc/procedures/parva_parse.md`: continuation-line join rule,
  fidelity gate, why length is report-only, and how to adopt a baseline
  only after a repair.
- Update `ARCHITECTURE.md` store-QA description and `pending.md`.
- Archive this proposal and add a `completed.md` entry.

## 5. Done when

- `normalize_verses.parse()` and `render_extract.parse_md()` agree on full
  English for wrapped verses; unit tests cover the stop rules.
- `ingest_check` reports `english_prefix=0` for every parva (or only
  documented allowlisted source continuations).
- `render_extract --preflight-only` refuses a deliberately truncated
  fixture store.
- Vana saturation repair is applied and logged; `store_check` passes;
  Vana chunks have complete serving embeddings; freshness is ALL FRESH;
  Adi/Sabha golden MRR does not regress.

## 5a. Execution status (2026-12-20)

- **S1 executed:** `helpers/verse_md.py` now owns the shared verse-key,
  dagger, stop-line and English-block join rules; `normalize_verses.parse()`
  accumulates continuation lines; `render_extract.parse_md()` delegates to
  the same parser. `tests/test_verse_md.py` covers wrapped lines, ranged
  verses, apparatus stops, Devanagari stops and idempotence.
- **S2 executed:** `ingest_check.english_fidelity()` reports
  `english_exact / english_prefix / english_md_prefix / english_divergent /
  english_missing_md / english_multi_marker / english_colophon_mismatch`
  per parva; `english_prefix` is gated once a baseline adopts it, and
  `render_extract` preflight runs the census when the baseline has the key.
  `tests/test_ingest_fidelity.py` pins prefix-fails / genuine-short-passes /
  multi-verse-md-prefix-passes.
- Current census: Adi prefix=0, Sabha prefix=0, Vana prefix=0
  (exact=12,149, divergent=62). S3/S4 executed below.

- **S3 executed:** `helpers/repair_english_saturation.py` repaired 10,367
  Vana prefix rows from the md (report
  `doc/improvements/store_english_saturation_repair_20261220.json`),
  regenerated `english_folded`, NULLed stale embeddings and re-embedded
  them. Vana `shloka_chunks` was rebuilt for the changed text: 13,031
  rows, 0 NULL serving embeddings; store total 29,959 chunks.
  `store_check` passes.
- **S4 executed:** `english_prefix=0` is adopted in
  `doc/ingest_baseline.json`; `ingest_check --check`, preflight,
  `fresh.py` and `make story-qa` are green. Proposal archived.

## 6. Non-goals

- Do not re-OCR Sanskrit or touch `sanskrit` cells.
- Do not rewrite genuine short cells: complete dialogue tags, name lists,
  colophons and source-style em-dash continuations stay.
- Do not use a length threshold as a failure signal.
- Do not auto-apply ambiguous multi-marker rows without a page/md check.
- No RDF/OWL/Turtle; this is a store and pipeline fidelity gate.
