# Apparatus orphan-line audit — 2026-12-25 (D6 closure check)

Method: `/mnt/data/tmp/opencode/apparatus_orphan_audit.py` — runs
`helpers/apparatus_fresh.parse_raw(..., orphan_lines=...)` over each parva's
`*_pdftotext.txt`, then classifies orphans by context (Devanagari fraction,
runner-header shape, front matter, `verse_wrap_en` chain, blank-line-separated
prose). Raw counts: `/mnt/data/tmp/opencode/apparatus_orphan_audit.json`.

## Current census

| parva | rows | orphans | sanskrit_fragment | runner_header | front_matter | verse_wrap_en | prose_candidate | other_short |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 (Adi) | 6,809 (+24) | 9,957 | 80 | 3 | 97 | 9,772 | 3 | 2 |
| 2 (Sabha) | 2,694 (+5) | 4,119 | 76 | 3 | 88 | 3,952 | 0 | 0 |
| 3 (Vana) | 7,321 (+421) | 11,654 | 75 | 3 | 88 | 11,483 | 0 | 5 |

Baseline before the Dec-19 parser fixes is in
`doc/improvements/apparatus_orphan_audit_20261219.md`: `prose_candidate` orphans
were 2,316 / 898 / 5,474. The Dec-19 fixes (joint `COMMENTARY` headers,
titled/untitled banner-block prose, banner rubric consumption) recovered 24 / 5 /
421 rows and eliminated every real commentary-entry loss.

## The 3 remaining Adi `prose_candidate` lines

Line numbers are `splitlines()` numbers from `apparatus_orphan_audit.json`
(form-feeds also split lines, so they drift ahead of grep/sed numbers).

1. `line 73982`: `And the unconquered, great-minded` — between `[1.68.26] ...`
   (`line 73979`) and `[1.68.27] ...` (`line 73984`); a blank line separates it
   from the preceding verse-block line, so the `verse_wrap_en` chain heuristic
   misses it. It is a wrapped English verse fragment belonging to `[1.68.26]`.
2. `line 130102`: `Therefore this son of yours shall indeed be pale (pāṇḍu); and this`
3. `line 130103`: `very name (Pāṇḍu’) shall be his in this world, O fair-faced one!’`
   — both follow `[1.115.24] ...` (`line 130099`) across a blank line and
   precede `[1.115.25]` (`line 130105`). Wrapped English verse continuation of
   `[1.115.24]`.

All three are verse-wrap continuations broken by blank lines, not lost
apparatus entries. The 2 `other_short` Adi lines and 5 Vana lines are likewise
short stray fragments with no entry home.

## Verdict (D6)

No demonstrable entry loss remains. `make apparatus-check` passes (parvas 1–3,
schema validated). Per the defect-class registry
(`doc/improvements/archive/tooling/defect_classes_2026_12_25.md` §D6), D6 stays a
tolerated warning class with **no repair arc**; parser work would only be
justified by a newly demonstrated entry loss.
