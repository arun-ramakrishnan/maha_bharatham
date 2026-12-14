# Pending improvements

Open items with their revisit triggers; executed work is recorded in
`completed.md` and, when a proposal existed, in `archive/<area>/`.

- **Corpus-wide per-word Word-by-word rewrite — DEFERRED 2026-12-14**:
  328 files still carry roman semicolon-style (278 files, 3,924 lines)
  or Devanāgarī-phrase-hybrid (58 files, 292 lines) glosses; the
  per-word `·` rule is codified and the 62 roman-dash files are done.
  Proposal: `proposals/wbw_uniform_rewrite_2026_12_14.md`.
  Revisit trigger: before Sabha Parva renders reach batch scale, or when
  corpus consistency becomes a review criterion. Worklist:
  `/mnt/data/tmp/opencode/render260/wbw_v2_worklist.txt` (regenerate
  with the audit recipe in the proposal).

- **Validation layer (OKF frontmatter, static checks, md-lint) — DEFERRED
  2026-12-14**: no validation outside the story gates today; port the
  findata-graph stack. Proposal:
  `proposals/validation_layer_2026_12_14.md`. Revisit trigger: after
  Ādiparva wrap-up (judge gate → COVERAGE flips → story_nav →
  katha_fresh → operator commit), so the frontmatter backfill stamps the
  final prose renders with the real per-file model id.
