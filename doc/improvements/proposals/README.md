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
  add a store invariant gate; S4 Vana `shloka_chunks` is deferred to a
  fresh arc.
