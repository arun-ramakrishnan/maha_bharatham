# Pending improvements

Open items with their revisit triggers; executed work is recorded in
`completed.md` and, when a proposal existed, in `archive/<area>/`.

- **Word-by-word v3 rewrite slice — PARKED 2026-12-15**: the 328-file
  v2 rewrite (roman-semicolon + hybrid styles) is complete in the
  `story_fixes` patch (328 files, 5,295 line pairs, all PASS
  `story_check --no-cache`). The grammar-audit coverage gate found a
  further **248 files / 3,902 Word-by-word lines** (sambhava 110,
  arjunavanavasa 40, viduragamanarajyalabha 36, khandavadaha 28,
  svayamvara 21, caitraratha 10, anukramanika 3; 170 files score zero)
  whose lines are bare `word (English sense)` with no grammar tags or
  weak-render labels. They need a v3 rewrite slice (same 3-lane batch
  workflow as v2) before the grammar audit covers the whole corpus.
  Proposal: `proposals/wbw_uniform_rewrite_2026_12_14.md` (S3).
  Parked 2026-12-15 (no token quota); revisit when quota is restored.
  Pending close-out after that: `story_nav --apply`, one
  `katha_fresh.py --update` pass, proposal close-out, Sabha Parva.

- **Validation layer (OKF frontmatter, static checks, md-lint) — DEFERRED
  2026-12-14**: no validation outside the story gates today; port the
  findata-graph stack. Proposal:
  `proposals/validation_layer_2026_12_14.md`. Revisit trigger: after
  Ādiparva wrap-up (judge gate → COVERAGE flips → story_nav →
  katha_fresh → operator commit), so the frontmatter backfill stamps the
  final prose renders with the real per-file model id.

- **Grammar audit leg — baseline done 2026-12-15, label-fix pass
  pending**: `story_check.py --grammar` now runs the per-word audit with
  `helpers/audit_grammar.py` (verdicts agree/limitation/mismatch/
  lacuna/no_parse/skipped; recorded parser limitations in
  `Parvas/database/grammar_audit_limitations.json`, 158 keys covering
  351 tokens), enforces a 90% grammar-tag coverage floor
  (`--grammar-min-coverage`, `--grammar-advisory` opt-out) and writes
  `Parvas/database/grammar_audit_triage.json` via
  `helpers/audit_triage.py`. Baseline v4 over 665 files: agree 50,518,
  limitation 351, mismatch 187, lacuna 993, no_parse 8,076,
  skipped 23,850, coverage 71.6%, 98.95% of parsed; 254 files below the
  90% floor (248 legacy weak-render + 6 partial). `mismatch` = 112
  label-edit candidates in 87 covered files + 75 in legacy files
  (deferred with v3). Pending: **(1)** label-fix pass over the 112
  mismatches in 87 files (after operator commits `story_fixes` +
  `sanskrit_audit`); **(2)** v3 rewrite slice above.
