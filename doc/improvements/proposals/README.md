# Live proposals

Home for proposals awaiting execution. File a proposal here BEFORE
starting multi-slice work; keep the YAML frontmatter current
(`status: proposed | deferred | executed`), and on execution move the
file to `../archive/<area>/` in the same change.

Naming: lowercase snake_case, topical, optional `_YYYY_MM_DD` suffix
(e.g. `wbw_uniform_rewrite_2026_12_14.md`).

## Current live proposals

- `ocr_python315_onnxruntime_2026_12_16.md` — unblock indra-ocr on
  CPython 3.15 (onnxruntime cp315 wheels); blocked upstream on
  microsoft/onnxruntime#33271 / PR #33359. Interim: side venv
  `venv-ocr314`.
- `shloka_store_quality_2026_12_19.md` — recover 73 missing Sanskrit
  cells, audit English noise, backfill/retire `bori_ce` and `page`,
  complete Vana `shloka_chunks`, and add a store invariant gate.
- `story_quality_checks_2026_12_19.md` — fix Adi blockquote drift
  (49 files / 78 drifts), implement static checks 5–6, add citation
  consistency checks, persist the sha256-bound Sabha bulk-judge ledger,
  and wire validation gates.
- `apparatus_addenda_quality_2026_12_19.md` — classify apparatus orphan
  lines, add completeness/embedding gates, decide OKF addendum export,
  and record post-refresh apparatus eval.
- `okf_ontology_extensions_2026_12_19.md` — extend the parva enum,
  record model provenance and structured citations, add an
  apparatus/addendum schema and master ontology/roster doc, add
  `section_kind`, and derive story-to-verse citation edges.
