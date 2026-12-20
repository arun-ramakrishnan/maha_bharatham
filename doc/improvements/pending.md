# Pending improvements

Open items with their revisit triggers; executed work is recorded in
`completed.md` and, when a proposal existed, in `archive/<area>/`.

- **Sabha story layer (2026-12-16)**: store, Sanskrit, embeddings and
  golden eval are complete for parva 2; the remaining story ranges are
  listed in `Parvas/Sabha_Parva/stories/COVERAGE.md` (2.2.41 … 2.103.*).
  Render + judge + story_nav per `doc/procedures/story_render.md`.
  Katha refresh is no longer parked: completed 2026-12-20 with 0 drift
  and 15,540 citations.
- **OCR on CPython 3.15 (parked 2026-12-20)**: indra-ocr has no
  onnxruntime cp315 wheel. Interim OCR venv:
  `/mnt/data/tmp/opencode/venv-ocr314`. Revisit when upstream wheels land
  (`microsoft/onnxruntime#33271`, PR #33359); proposal
  `doc/improvements/proposals/ocr_python315_onnxruntime_2026_12_16.md`.
