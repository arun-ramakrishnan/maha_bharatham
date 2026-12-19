---
title: "Story/katha quality checks — blockquote drift, static checks 5–6, citation audit, judge ledger"
status: executed
filed: "2026-12-19"
closed: "2026-12-19"
area: "Parvas/*/stories, helpers/validators/static_checks.py, helpers/render_resync.py, doc/improvements"
slices:
  - id: S1
    title: "Fix Adi blockquote drift (49 files, 78 drifted call sites)"
    status: complete
  - id: S2
    title: "Implement deferred static checks 5 (verbatim audit) and 6 (reserved files)"
    status: complete
  - id: S3
    title: "Add story citation/prose consistency check"
    status: complete
  - id: S4
    title: "Persist sha256-bound Sabha bulk-judge ledger and freshness gate"
    status: complete
  - id: S5
    title: "Wire new checks and full validation into Makefile"
    status: complete
  - id: S6
    title: "Closeout validation after katha_fresh returns"
    status: complete-with-residual
---

# Story/katha quality checks — drift, static checks, citations, judge ledger

**Closed 2026-12-19.** S1–S5 complete. S6 closeout validations were run;
`katha-check` was deliberately left stale per operator ruling (2026-12-19),
so `make validate` / `make maint-check` still stop at the katha leg. Details,
counts and residual are in `doc/improvements/completed.md` and
`doc/improvements/pending.md`. Ledger:
`doc/improvements/bulkjudge_sabha_20261219.json`.

**Date:** 2026-12-19 · **Status:** EXECUTED (katha residual) · **Priority:** high ·
**Area:** `Parvas/*/stories/*.md`, `helpers/validators/static_checks.py`,
`helpers/render_resync.py`, `doc/improvements/`

## Evidence snapshot (2026-12-19)

- Current story gates are green: Adi `story_check --grammar --no-cache`
  665/665 PASS; Sabha 242/242 PASS; `story_nav --check` reports 0
  missing/wrong chain links in both parvas.
- `render_resync.py --parva 1` reports blockquotes exact-match 5,380,
  **drifted 78 across 49 files**; Sabha has 0 drifted. Most drift is
  speaker-heading/OCR debris in older Adi renders, but the store must be
  authoritative.
- `helpers/validators/static_checks.py` implements only checks 1–4;
  checks 5 (verbatim spot-audit) and 6 (reserved-file rules) are still
  deferred per `doc/okf/validation_layer.md`.
- Sabha bulk-judge verdicts (208 PASS / 34 FAIL first pass; 242/242 after
  fixes and re-judging) live only in
  `/mnt/data/tmp/opencode/bulk_judge_sabha/*.verdict.txt`; only the
  digvijaya review record is committed in-repo.

## S1 — Fix Adi blockquote drift

1. Generate the full drift report for parva 1 and classify each of the
   78 findings: speaker-header mismatch, truncated verse, OCR glyph
   variant, or genuine store cell issue.
2. Apply `render_resync.py` only where the store cell is authoritative;
   handle intentionally preserved printed glyphs explicitly (never
   silently overwrite a documented printed reading).
3. Re-run `render_resync.py --parva 1` (expect drifted 0), full
   `story_check --parva 1 --grammar --no-cache`, and `render_resync
   --parva 2` regression (0).
4. Record the repair count and method in each affected file's Pipeline
   note where content changed, and in a repair log.

**Done when:** `render_resync --parva 1` and `--parva 2` both report 0
drifted; all affected files PASS `story_check`.

## S2 — Implement static checks 5 and 6

1. **Check 5 — verbatim spot-audit:** validate blockquotes against store
   cells for a sample (configurable N) or all audited files; report
   `drifted`/`missing` without rewriting. Reuse `render_resync` logic to
   avoid duplicate parsers.
2. **Check 6 — reserved-file rules:** `COVERAGE.md` ends with a newline,
   table columns are consistent (MD056 class), no stray/untracked files
   inside `stories/`, non-`COVERAGE` markdown only.
3. Update `doc/okf/validation_layer.md` to move checks 5–6 from deferred
   to active; add unit tests / temp fixtures proving pass and fail paths.
4. Run `--full` across all current story files and report timing.

**Done when:** both checks run under `story-qa` / `validate`, fail on a
synthetic bad fixture, and the full corpus is clean.

## S3 — Story citation/prose consistency check

Add a read-only `helpers/story_citation_check.py` (or extend
`story_check.py`) that:

- extracts every `p.a.v` / `p.a.v–w` citation in Story Analysis, Themes,
  "What comes next", and pipeline references;
- verifies each cited verse exists in `shlokas.duckdb`;
- flags citations outside the file's own verse range unless explicitly
  marked as cross-reference (bulk judge repeatedly caught out-of-range
  theme citations);
- verifies Sanskrit snippets quoted in prose are substrings of the cited
  store cell (with normalized whitespace/danda handling);
- optionally warns when a proper name in Character studies is absent
  from the file's own verse range and not marked as external.

Wire as warnings first for one full corpus pass, fix clear failures,
then promote existence/range checks to errors.

**Done when:** a dry-run report exists for Adi and Sabha, real defects
are fixed, and the check is wired into `make story-qa`.

## S4 — Persist sha256-bound Sabha bulk-judge ledger

1. Convert the Sabha bulk-judge verdict files into a committed ledger
   following `bulkjudge_digvijaya_20261217.json` / review record style:
   file path, sha256 at verdict time, verdict, findings, fix/re-judge
   status, model/timing where available, generated timestamp.
2. Store at `doc/improvements/bulkjudge_sabha_20261218.json` (date the
   judging closed) and reference it from `completed.md`/pending notes.
3. Add a freshness checker: for each ledger entry, hash the current file
   and fail if it differs without a newer verdict entry (warn on
   unrecorded edits). Include a regeneration command/invocation note.
4. Do the same for Adi if a complete per-file verdict ledger is missing.

**Done when:** ledger is committed, every Sabha story hash matches, and
the freshness check is part of validation.

## S5 — Makefile and gate wiring

- Add targets (names to confirm): `store-qa`, `story-citation-check`,
  `judge-check`.
- Include them in `make validate` as appropriate: keep pre-commit fast
  (`--dirty` / sampled spot-audit) and provide `FULL=1` for full-corpus
  audit; ensure `make maint-check` runs the store and judge checks.
- Document the split in `doc/okf/validation_layer.md` and
  `doc/procedures/story_render.md`.

**Done when:** `make validate` and `make maint-check` run the new checks
and pass on the current tree.

## S6 — Closeout validation after `katha_fresh` returns

1. Wait for the detached `katha_fresh --update` to finish (it is
   embedding 2,324 new texts; currently ~checkpoint 240/2324).
2. Run `make katha-check`, `fresh.py --check`, `make maint-check`, full
   `story_qa FULL=1`, both parva `story_check --grammar --no-cache`,
   `render_resync` on both parvas, and `story_nav --check`.
3. Record final counts and any residual warnings; update `pending.md` /
   `completed.md`.

**Done when:** every validation command is green and results are logged.
