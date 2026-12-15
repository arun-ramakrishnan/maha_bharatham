# Pending improvements

Open items with their revisit triggers; executed work is recorded in
`completed.md` and, when a proposal existed, in `archive/<area>/`.

- **Corpus grammar audit re-run — DONE 2026-12-15 23:06**: full re-audit
  under GRAMMAR_CACHE_VERSION 5 (all 665 files recomputed): 106,337
  scored tokens — agree 88,732, no_parse 15,048, lacuna 1,848, skipped
  680, limitation 656, mismatch 53; coverage 99.4% (v4 baseline 71.6%),
  agree-of-parsed 99.21% (98.95%). Triage:
  `Parvas/database/grammar_audit_triage.json` (untracked).

- **Label-fix pass — 53 mismatches in 30 files + one missed file**: fix
  the 53 label-edit candidates file by file
  (`triage.json → label_edit_candidates.by_file`; first entry
  sambhava_1_128_1-20 "निमित्तकृतम्" expected praTamAviBaktiH), and give
  sambhava_1_174_21-31 the v3 rewrite (11 Word-by-word lines, 0
  parseable tags — it slipped through the v3 slice) rather than
  hand-fixing it. Recorded parser limitations (184 keys covering 656
  tokens) stay out of the diff.

- **Sabha Parva setup — untouched**: `Parvas/Sabha_Parva/stories/` has
  only its COVERAGE.md. Render + judge + story_nav pass to follow the
  Ādiparva pattern once the katha refresh lands.

- **Katha refresh in flight (2026-12-15 night, run 4)**: full re-embed over
  the header-carrying corpus (batch 57/337, checkpoint 912/5392 at 23:07);
  log `/mnt/data/tmp/opencode/katha_fresh_20261215_run4.log`, completion
  marker `/mnt/data/tmp/opencode/katha_fresh_20261215_run4.exit`. After it
  lands: katha-check, then spot queries over `upaparva`/`adhyaya`.
