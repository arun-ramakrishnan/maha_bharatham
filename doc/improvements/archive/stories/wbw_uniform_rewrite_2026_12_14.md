---
title: "Corpus-wide per-word Word-by-word rewrite (328 files)"
status: executed
filed: "2026-12-14"
area: "Parvas/Adi_Parva/stories/ Word-by-word lines; doc/procedures/story_render.md rule 2"
slices:
  - id: S1
    title: "Roman semicolon-style Word-by-word lines (278 files, 3,924 lines)"
    status: executed 2026-12-15
  - id: S2
    title: "Devanāgarī phrase + EN hybrid Word-by-word lines (58 files, 292 lines)"
    status: executed 2026-12-15
  - id: S3
    title: "Untagged/bare Word-by-word lines found by grammar audit (248 files, 3,902 lines)"
    status: executed 2026-12-15
---

# Corpus-wide per-word Word-by-word rewrite (328 files)

**Date:** 2026-12-14 · **Status:** DEFERRED ·
**Area:** `Parvas/Adi_Parva/stories/` Word-by-word lines ·
`doc/procedures/story_render.md` rule 2

Parked deliberately: more crucial work in flight (Ādiparva close-out, one
`katha_fresh` pass, Sabha Parva setup). Revisit before Sabha renders reach
batch scale, or whenever corpus consistency becomes a review criterion.

## Update 2026-12-15 — EXECUTED (S3 done)

S3 ran as the Word-by-word v3 rewrite on 2026-12-15: **314 files / 3,981
Word-by-word line pairs** (sambhava 148, arjunavanavasa, viduragamanarajyalabha,
khandavadaha, svayamvara, caitraratha, anukramanika + the keeper-tail files),
every file PASS `helpers/story_check.py`. Landed in the `stories` stgit patch.
Post-rewrite triage (2026-12-15): grammar-tag coverage 96.4%,
agree-of-parsed 99.2%, 42 mismatch tokens in 21 files (label-fix pass
pending). The full-corpus audit re-run is queued behind the in-flight
katha refresh; a fresh cache-tag audit (GRAMMAR_CACHE_VERSION 5) will
re-baseline coverage/mismatch for the whole corpus.

## Update 2026-12-15 — S1/S2 executed, S3 discovered

S1+S2 were executed as the Word-by-word v2 rewrite (328 files, 5,295 line
pairs; all PASS `story_check --no-cache`; lives in the `story_fixes`
stgit patch). The grammar-audit baseline then exposed **S3**: 248 files
(3,902 Word-by-word lines) that the old pattern audit counted as
"compliant" because they contain Devanāgarī + `·`, but whose lines are
bare `word (English sense)` with no grammar tags (170 files score zero)
or weak-render labels. Distribution: sambhava 110, arjunavanavasa 40,
viduragamanarajyalabha 36, khandavadaha 28, svayamvara 21, caitraratha
10, anukramanika 3. They fail the new 90% grammar-tag coverage gate
(`story_check --grammar`). Parked 2026-12-15 (no token quota) — resume
with the same 3-lane batch workflow before Sabha renders.

## Context

`doc/procedures/story_render.md` rule 2 (codified 2026-12-14) mandates the
per-word Devanāgarī `·` style for every `**Word-by-word:**` line:

> `देवनागरीपद (grammar tag — sense) · पद (tag — sense) · …`

The 62 files identified in the first audit of this rule were rewritten
(56 files on 2026-12-14, plus 5 in an inline trial and 1 inline build).
A final directory sweep during that rewrite showed the first audit was
**incomplete**: the filter only matched roman glosses containing an em
dash, missing semicolon-style roman glosses and the Devanāgarī
phrase-hybrid style.

## Current state (audit of `Parvas/Adi_Parva/stories/`, 665 story files)

| style | lines | files |
|---|---|---|
| per-word Devanāgarī `·` (compliant) | 5,588 | 388 |
| roman phrase glosses (`śakuntalāyāḥ ca …` + sense) | 3,924 | 278 |
| Devanāgarī phrase + EN gloss (hybrid, e.g. `शूरो नाम… (a foremost Yadu…)`) | 292 | 58 |
| placeholder ("no store Sanskrit cell", "glosses unavailable") | 6 | 6 |

Non-compliant set: **328 files / ~4,482 lines** (mixed-style files counted
once). Distribution by upaparvan:

| upaparvan | non-compliant files |
|---|---|
| sambhava (1.70–1.186) | 236 |
| astika (1.13–1.53) | 55 |
| svayamvara (1.201–1.217) | 16 |
| caitraratha (1.187–1.198) | 13 |
| pancaka (1.199–1.200) | 5 |
| viduragamanarajyalabha (1.218–1.233) | 3 |

Exact worklist: `/mnt/data/tmp/opencode/render260/wbw_v2_worklist.txt`
(328 filenames; regenerate if tmp is cleared — see §Audit recipe).
The same directory holds `still_old_wbw.txt` (raw sweep output) and
`wbw_batches/` (the 62-file batch scaffolding from the completed pass).

## Audit recipe (reproducibility)

For each `**Word-by-word:**` line in every `*.md` under
`Parvas/Adi_Parva/stories/` (excluding `COVERAGE.md`):

- contains Devanāgarī **and** `·` → compliant per-word style
- contains Devanāgarī, no `·` → hybrid phrase style
- no Devanāgarī, contains `—` → roman dash style
- no Devanāgarī, matches `^(…)\.?$` or contains `unavailable` /
  `no store Sanskrit` → placeholder (not rewritable)
- otherwise → roman semicolon style

Caveat: this classifies by the label line only. Lines are single-line in
the current corpus; re-verify that assumption before bulk-editing.

## Execution plan (when activated)

1. **Batch relay:** 10 files per batch, one persistent subagent session,
   relaunched with the next batch file after each "done" report —
   the pattern that worked for the 62-file pass.
2. **Per file:** rewrite only `**Word-by-word:**` lines. Per-word
   Devanāgarī tokens (`·` separators), compounds split, verb roots shown
   where useful; OCR-damaged words get an intact-phrase roman-IAST gloss
   plus `(printed X)`; never invent Devanāgarī, never leave a word
   unglossed. Devanāgarī blockquotes and every other line stay
   byte-identical.
3. **Per file gate:** `.venv/bin/python3 helpers/story_check.py --no-cache
   <file>` must PASS; `git diff --stat` must show symmetric
   insertions/deletions equal to the number of WbW lines (scope guard).
4. **Placeholders:** leave the 6 placeholder lines untouched — flag them
   in a per-file `findings` entry instead of inventing Sanskrit.
5. **Provenance:** append `{"file", "verdict": "PASS-after-fix",
   "findings"}` entries to a rewrite log; run the audit recipe at the end
   and require the non-compliant set to be empty (placeholders exempt).
6. **Incremental katha refresh** after the batch (embed_cache.text_sha
   diffing re-embeds only changed sections; ~1.5 min per 1,240 sections).

## Risks / notes

- **Effort:** ~4,482 lines ≈ 7–9 h of subagent time in 10-file batches at
  the observed 62-file pace. Cheap on tokens (DeepSeek Flash Free did the
  62 pass at ~83 s/file).
- **Churn:** 328 shipped files change content; review diffs are
  WbW-line-only, but a corpus-wide sweep makes `git blame` on those lines
  uninformative for provenance. Prefer one dedicated patch/commit.
- **OCR uncertainty:** some hybrid-file words are reconstructed by
  conjecture today; the rewrite must preserve honest `(printed X)`
  markers rather than silently "fixing" them (same discipline as the
  62-file pass).
- **Judging:** after rewrite, a judge pass over a sample (not all 328)
  should check per-word quality; the 62-file cross-judge lessons apply:
  watch for positional-alignment glosses, debris MW senses, and frames
  reused across verses.
- **No change to verse text, translations, analysis prose, or coverage
  rows** — this is a Word-by-word-line-only transformation.

## Acceptance criteria

- Audit recipe reports 0 files with roman or hybrid WbW lines
  (placeholder lines exempt, recorded in a findings list).
- All touched files PASS `story_check.py --no-cache`.
- Each touched file's diff contains only WbW-line changes.
- One commit (or stg patch) dedicated to the sweep, with the log
  attached or summarised in its message.
