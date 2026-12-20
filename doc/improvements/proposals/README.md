# Live proposals

Home for proposals awaiting execution. File a proposal here BEFORE
starting multi-slice work; keep the YAML frontmatter current
(`status: proposed | deferred | executed`), and on execution move the
file to `../archive/<area>/` in the same change.

Naming: lowercase snake_case, topical, optional `_YYYY_MM_DD` suffix
(e.g. `wbw_uniform_rewrite_2026_12_14.md`).

## Current live proposals

- `ingest_english_fidelity_2026_12_20.md` — join wrapped verse English at
  ingest, gate store-vs-md saturation, and repair the 10,372 Vana rows
  (S1/S2 executed; S3/S4 pending).
- `ocr_python315_onnxruntime_2026_12_16.md` — unblock indra-ocr on
  CPython 3.15 (onnxruntime cp315 wheels); blocked upstream on
  microsoft/onnxruntime#33271 / PR #33359. Interim: side venv
  `venv-ocr314`.
