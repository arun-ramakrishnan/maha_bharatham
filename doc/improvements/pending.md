# Pending improvements

Open items with their revisit triggers; executed work is recorded in
`completed.md` and, when a proposal existed, in `archive/<area>/`.

- **Sabha Parva story renders — parse layer complete (2026-12-16)**:
  the store has parva 2 fully ingested — 4,383 verses across 103
  adhyāyas, Sanskrit attached 4,383/4,383 (16 OCR stragglers fixed
  today: 13 chunk re-OCRs at 400 DPI plus 9 danda-digit repairs under
  verse-sequence logic, manifest at
  `Parvas/Sabha_Parva/ocr_sanskrit/_danda_repair_20261216.json`),
  embeddings 4,383/4,383, golden eval MRR@10 0.692 (27/30 exact,
  `Parvas/Sabha_Parva/golden_queries.json`), end-to-end check green
  (sana_fresh, exact 2.1.1, semantic query). Remaining: the story
  layer — `Parvas/Sabha_Parva/stories/COVERAGE.md` ranges
  `2.1.1 … 2.103.*` are all ⏳; render + judge + story_nav per
  `doc/procedures/story_render.md` (katha picks the stories up
  automatically once they exist). OCR note: indra-ocr cannot install
  on CPython 3.15 (no onnxruntime wheel) — OCR runs use the throwaway
  3.14 venv at `/mnt/data/tmp/opencode/venv-ocr314`.
