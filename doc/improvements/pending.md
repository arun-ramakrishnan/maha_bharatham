# Pending improvements

Open items with their revisit triggers; executed work is recorded in
`completed.md` and, when a proposal existed, in `archive/<area>/`.

- **OCR on CPython 3.15 (parked 2026-12-20; still open 2026-12-30)**:
  indra-ocr has no onnxruntime cp315 wheel (PyPI latest 1.32.0 ships
  cp314 wheels only, 0 cp315). OCR runs from the findata-graph Python
  3.14 venv `/home/arun/Research/findata-graph/.venv` (Python 3.14.11,
  onnxruntime 1.32.0) — the only correct OCR venv (verified 2026-12-30,
  used for the Udyoga OCR). Main repo `.venv` (3.15) still has no
  onnxruntime. Revisit when upstream wheels land
  (`microsoft/onnxruntime#33271`, PR #33359); proposal
  `doc/improvements/proposals/ocr_python315_onnxruntime_2026_12_16.md`.
