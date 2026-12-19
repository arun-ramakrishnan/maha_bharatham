---
title: "Apparatus/addenda quality — orphan-line audit, completeness gates, addendum export"
status: executed
filed: "2026-12-19"
area: "helpers/apparatus_fresh.py, Parvas/database/katha.duckdb apparatus, Parvas/*/*_pdftotext.txt, doc/okf"
slices:
  - id: S1
    title: "Classify orphan prose lines and fix parser loss if any"
    status: executed
  - id: S2
    title: "Add apparatus completeness and embedding gates"
    status: executed
  - id: S3
    title: "Export apparatus/addenda as OKF notes or document DB-only policy"
    status: executed
  - id: S4
    title: "Run apparatus eval and verify post-refresh store"
    status: executed
---

# Apparatus/addenda quality — orphan audit, completeness gates, export

**Date:** 2026-12-19 · **Status:** EXECUTED · **Priority:** medium ·
**Area:** `helpers/apparatus_fresh.py`, `Parvas/Apparatus` rows in
`Parvas/database/katha.duckdb`, raw `*_parva_pdftotext.txt` files

## Evidence snapshot (2026-12-19)

`apparatus_fresh.py --parva N` check mode reports:

| parva | rows | chapter | spread | commentary | orphan prose lines |
|---|---:|---:|---:|---:|---:|
| Adi | 6,785 | 260 | 2,000 | 4,525 | 12,358 |
| Sabha | 2,689 | 103 | 795 | 1,791 | 5,020 |
| Vana | 6,900 | 315 | 2,190 | 4,395 | 29,916 |

- Chapter-row counts match adhyaya counts (260/103/315) and adhyaya
  coverage is contiguous for all three parvas; upaparva detection finds
  19 Adi / 7 Sabha / 21 Vana names.
- The orphan-line counts are large. Samples include page headers, short
  Sanskrit fragments, and page-number noise, but we have not proved that
  all orphans are intentional noise; parser drift or dropped commentary
  cannot be ruled out from counts alone.
- `apparatus` currently shows STALE in `master_query --stats` because
  `katha.duckdb` is writer-locked by the in-flight `katha_fresh --update`.
- Serving/eval design and known limits are in
  `doc/design/search_enhancements.md` §§7–8 and
  `doc/procedures/apparatus_index.md`.

## S1 — Classify orphan prose lines

1. For each parva, capture the orphan lines with source file + line
   number and classify them into: page/runner headers, verse text,
   commentary/translation spill, Sanskrit fragments, or unknown.
2. Compare a sample against the PDF page and the English translation to
   distinguish intentional layout noise from lost editorial prose.
3. Fix `apparatus_fresh.py` parsing rules for any real loss; preserve
   raw provenance and re-run check mode.
4. Write a small audit report (counts by class, examples, date) under
   `doc/improvements/` or the proposal archive.

**Done when:** every orphan class is named, real losses are fixed, and
the remaining orphan rate is documented as expected noise.

## S2 — Completeness and embedding gates

1. Add check-mode assertions to `apparatus_fresh.py --parva N`:
   - chapter row count == adhyaya count;
   - adhyaya coverage contiguous and ranges valid;
   - non-zero spread/commentary rows per parva;
   - `embedding_granite` NULL count == 0 when the store is unlocked;
   - row counts by kind do not regress against a versioned baseline.
2. Make `--check` exit nonzero on a regressed/gapped parva (or print
   explicit warnings with stable codes), while keeping the no-write
   contract.
3. Add the same apparatus check to `make maint-check` and
   `make validate`.
4. Update `doc/procedures/apparatus_index.md` with expected counts and
   failure handling.

**Done when:** a deliberately broken fixture/limited-parva run fails the
check and the real three parvas pass after refresh.

## S3 — OKF addendum export/policy

1. Decide whether apparatus rows should remain DuckDB-only (serving
   index) or become first-class OKF addenda markdown/JSON notes.
2. If first-class, implement an export/schema path: one OKF addendum per
   chapter/spread/commentary note with `type`, `kind`, `parva`,
   `upaparva`, `adhyaya`, `verse_start`, `verse_end`, `title`,
   `recension`, `bori_ce_refs`, `source_page`, `status`, `generated`,
   `sources`; references must resolve to the addendum schema in
   `doc/okf/` (coordinate with the OKF/ontology proposal).
3. Keep the single-writer rule: export is read-only from `katha.duckdb`
   after refresh; never let a markdown sync fight the DB writer lock.
4. If not exporting, explicitly document "apparatus is a derived search
   index, not OKF source" in `doc/procedures/apparatus_index.md` and
   `doc/okf/validation_layer.md`.

**Done when:** either export path + schema/validator is implemented and
spot-checked, or policy is documented unambiguously.

**Executed (2026-12-19):** DB-only serving policy documented in
`doc/procedures/apparatus_index.md` and `doc/okf/validation_layer.md`
(no per-chapter markdown export). Target metadata contract added as
`doc/okf/apparatus.v1.json` + generated `doc/okf/apparatus_keys.md`;
`helpers/validators/apparatus_schema.py` validates fixtures and all
16,824 store rows (`--validate-store`), wired into `make apparatus-check`.

## S4 — Eval and post-refresh verification

1. After `katha_fresh` releases the lock, run `apparatus_fresh --parva
   1`, `--parva 2`, `--parva 3` check mode and verify granite NULL = 0.
2. Run `eval_golden.py --apparatus --dedup` (and `--rrf`) against
   `Parvas/eval/katha_golden.json`; record baseline vs post-refresh
   numbers in the proposal/completed record.
3. Run `fresh.py --check`, `make katha-check`, and
   `master_query --stats` to confirm all legs fresh.
4. Keep `embedding_white` documented as experimental/non-serving unless
   a later decision changes serving defaults.

**Done when:** post-refresh checks pass and eval numbers are recorded.

**Executed (2026-12-19):** apparatus checks pass on all three parvas
(granite NULL 0); `eval_golden.py --apparatus --dedup --golden
Parvas/eval/katha_golden.json` MRR@10 0.038 (4/41 hit@10, hit@1 1/41)
and `--rrf` MRR@10 0.167 (10/41, hit@1 5/41), matching the pre-S1
backup for dedup (no regression). `fresh.py --check` is fresh after
restamp except the katha section leg, which remains stale by the
operator's earlier ruling. `embedding_white` stays
experimental/non-serving.
