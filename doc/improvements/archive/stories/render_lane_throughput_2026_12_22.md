---
title: "Render lane throughput without quality loss"
status: executed
filed: "2026-12-22"
area: "helpers/render_extract.py, helpers/bulk_judge.py, Makefile, doc/procedures/story_render.md"
slices:
  - id: S1
    title: "Stage extracts and repairs on the host before lanes"
    status: "executed 2026-12-22"
  - id: S2
    title: "Pin the lane model explicitly; keep the §8.2 lane cap"
    status: "executed 2026-12-22"
  - id: S3
    title: "Front-load grammar limitations; one --grammar --no-cache pass per file"
    status: "executed 2026-12-22"
  - id: S4
    title: "Harden judge prompts: exact next range + mechanical name checklist"
    status: "executed 2026-12-22"
  - id: S5
    title: "Batch host-side gates in one closeout target"
    status: "executed 2026-12-22"
---

# Render lane throughput without quality loss

**Date:** 2026-12-22 · **Status:** EXECUTED (machinery landed; trials run; see log below) · **Priority:** medium

## Problem

Render wall-time is dominated by model round-trips, not local scripts.
Measured on the Sabha inline trials (2026-12-16):

- `2.26` (13 verses, one file): **851 s** total — composition 377 s,
  fetch/read 413 s, inject 0.4 s, checks 39 s.
- `2.27` (25 verses): **1721 s** total — composition 456 s and
  **grammar triage/limitations/reruns 1159 s**.

Delegated Hy4-flash lanes did 31 files in about 30 minutes (~1 min/file)
on the Vana 3.31–3.50 arc, but the arc still needed 18 fix notes and four
rounds on `arjunabhigamanparva_3_37_41-60.md`. The rework was concentrated
in rubric rules 4 (character coverage) and 6 (what-comes-next), plus
Storyline sections importing verses from the next file's range.

## Goal

Cut wall-time and rework without weakening any gate or changing what is
accepted: `story_check`, blockquote diffs, COVERAGE, `story_nav`,
`render_resync` and the bulk judge keep their current pass criteria.

## Non-goals

- No model swap for render, no smaller quantization, no shorter clipping
  cap (15 sections already clip at 15k chars).
- No gate relaxation, no non-verbatim blockquotes, no lane edits to
  stores, OCR, COVERAGE.md or nav.
- No change to the §8.2 max-2 concurrent delegated sessions unless the
  operator explicitly overrides it.

## S1 — Host-side staging before lanes

Today each lane re-derives extract and re-discovers gaps. The host should
pay that once:

1. Run `render_extract.py --parva P --adhyaya A --lo L --hi H` per file
   on the host, keep the output, and hand each lane a self-contained
   extract file plus the known gap list.
2. Do OCR danda/marker repairs and store-cell repairs on the host before
   launching lanes (as done for Vana 3.31–3.50: 23 danda repairs across
   16 chunks, 8 store cells, backups + JSON logs under
   `Parvas/Vana_Parva/ocr_sanskrit/`).
3. Lanes read staged extracts; they do not touch OCR or stores.

Cheap code support: an `--outdir` option on `helpers/render_extract.py`
that writes one extract file per rendered file (plus a manifest) instead
of only stdout.

## S2 — Pin the lane model; keep the lane cap

- Every delegated lane/judge session is launched with an explicit
  `model: "opencode-go/hy4-flash"`. A 2026-12-21 batch inherited the
  wrong default (DS V4) and produced too many errors; the operator shut
  those lanes down.
- Keep at most **2** concurrent delegated sessions (`story_render.md`
  §8.1a/§8.2 "max-2 keep-alive"). A 3-lane experiment is only allowed
  with an explicit operator override recorded in the session.

## S3 — Front-load grammar limitations

`2.27` spent 1159 s in triage/limitation/rerun loops. Instead:

1. Collect parser-gap keys once and record them in
   `Parvas/database/grammar_audit_limitations.json` before rendering
   (format: `token|kind|sorted-cases|number|gender|lakara|person|categories`).
2. Run `story_check.py <file> --grammar --no-cache` exactly once per
   file after the limitations are in place. The grammar report is cached
   by file SHA in `Parvas/database/grammar_audit_cache.json`, so any later
   limitations change requires `--no-cache` again.

## S4 — Harden judge prompts

In `helpers/bulk_judge.py` `RUBRIC`/`build_prompt`:

- Add the **exact next range and next filename** from the parva's
  `COVERAGE.md` row after the judged file, so rule 6 is checkable rather
  than interpretive ("points to a real next range" is currently the most
  common fail).
- Add a mechanical **name checklist**: list the proper names appearing in
  the store evidence for the judged span and require each to appear in
  the character studies (or be explained). This turns rule 4 into an
  explicit enumeration without inventing names.
- State that Storyline/Story Analysis/Themes/What-comes-next must not
  quote verses outside the judged file's span (the dominant defect class
  in the 3.31–3.50 judge round).

## S5 — Batch host-side gates in one closeout target

Add `make render-closeout PARVA=N` that runs, in order:

1. `story_check --parva N --grammar --no-cache`
2. `render_resync --parva N --apply` (then assert drift 0)
3. `story_nav --apply --force --parva N` then `story_nav --check`
4. `judge_ledger.py --check`

so the host runs the gates once at the end instead of each lane triaging
its own copy.

## Verification

- `static_checks.py --full` 9/9 after code/doc changes.
- `judge_ledger.py --check` still green (no ledger hashes change from
  prompt-template edits; ledger hashes cover story files, not prompts).
- `story_check --parva 3 --grammar --no-cache` unchanged pass counts.
- `render_resync.py --parva 3` drift 0.

## Rollback

Each slice is independent: revert the single helper/Makefile/doc hunk;
no data migration is involved.

## Implementation log (2026-12-22)

- S1: `helpers/render_extract.py` gained `--outdir DIR` (tee to
  `DIR/<parva>_<adhyaya>_<lo>-<hi>.txt`, console output kept); smoke run
  `3.31.1-3` → `gaps: none`.
- S2/S3: documented in `doc/procedures/story_render.md` §8.2 (model
  pinning; grammar limitations front-loaded, one `--grammar --no-cache`
  pass per file).
- S4: `helpers/bulk_judge.py` rubric now has rule 9 (span discipline),
  rule 6 anchored to the exact next COVERAGE row, rule 4 backed by a
  mechanical NAME CHECKLIST from `helpers/name_aliases.py`; dry-run on
  `arjunabhigamanaparva_3_37_41-60.md` emits both blocks.
- S5: `make render-closeout PARVA=N` added (story-check grammar no-cache
  → render_resync apply + audit → story_nav apply + check → judge ledger
  check).
- Trial 2026-12-22 (SubQ Savant 1.4, the slowest model): rendered
  3.51.1–20 (20 verses) with the staged-extract workflow. Staging 1.2 s
  (`gaps: none`), composition+write 7 m 38 s (08:29:10 → 08:36:48 IST),
  all gates by ~08:38: story_check PASS verses=4 groups,
  GRAMMAR scored=189 agree=169 limitation=1 mismatch=0 lacuna=3
  no_parse=16 coverage=92.2% (floor 90), render_resync drift 0,
  story_nav 0 missing/0 wrong, static checks 9/9, judge ledger green.
  Total ≈ 9 min for 20 verses (~0.45 min/verse) vs the recorded SubQ
  whole-file 245 s / ~3.2 min per smaller file.
- Trial 2026-12-22 (Muse Ember, after SubQ shelved as too slow):
  rendered 3.51.21–31 (11 verses; adhyāya 51 ends at v.31, so the
  requested 21–40 caps at 21–31). Staging 1.1 s at 08:42 IST
  (`gaps: none`), draft written by 08:43:24, all gates done 08:43:51
  (≈2 min total). GRAMMAR scored=110 agree=94 limitation=0 mismatch=0
  lacuna=0 no_parse=16 coverage=92.4%; resync drift 0 (2181 exact);
  nav 0/0; static 9/9; judge ledger green. Compare SubQ trial above
  (20 verses ≈9 min, composition 7 m 38 s): per-verse wall-clock this
  trial is roughly 2–3× faster, consistent with convo_search request
  medians (Ember 2.8 s vs SubQ 11.6 s, p90 101.9 s).
- Trial 2026-12-22 (DeepSeek V4.1 Flash): rendered 3.52.1–20
  (20 verses). Staging 1.1 s at 08:46:41 IST (`gaps: none`), draft
  written by 08:49:45, grammar gate done 08:49:56, static/ledger done
  08:50:14 (≈3.5 min total). GRAMMAR scored=216 agree=182 limitation=3
  mismatch=0 lacuna=6 no_parse=25 coverage=91.5% (floor 90);
  resync drift 0 (2201 exact); nav 0/0; static 9/9; judge ledger green.
- Trial 2026-12-22 (Hy4-flash, inline, same staged-extract format):
  rendered 3.53.1–20 (20 verses). First staging at 09:04:32 IST
  (1.16 s) reported `missing_sk=[11]`; host repaired one OCR marker
  (॥ ५१ ॥ -> ११) in `even_0914-0928.txt` with backup/log, re-staged at
  09:05:15 (1.11 s) -> `gaps: none`. Draft written 09:07:37 IST
  (composition ≈3.1 min). Grammar gate found one label mismatch
  (सरजः labelled nom. pl. f.; parser has nom. sg. m.), fixed by
  09:09:43; final grammar PASS scored=254 agree=223 limitation=1
  mismatch=0 lacuna=6 no_parse=24 coverage=98.4%. Total ≈5.5 min
  from first staging to final gate, versus SubQ ≈9 min / Ember ≈2 min
  (11 verses) / DeepSeek ≈3.5 min for 20 verses.

## Operator ruling (2026-12-22, m08504)

Keep `opencode-go/hy4-flash` as the default render model for now — "seems
the best model overall." SubQ is shelved as unusably slow; Ember is the
fastest inline single but was only trialled on 11 verses; DS V4.1 Flash
matched Ember per verse; Hy4-flash is retained for its gate quality and
2-lane throughput. Every delegated render/judge session must still be
launched with the explicit model pin (S2); the §8.2 max-2 keep-alive cap
stays unless overridden.
