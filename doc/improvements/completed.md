<!-- markdownlint-disable MD041 -- first line is intentionally bold metadata, not a heading -->

**Generated**: 2026-12-14
**Total completed**: 1 item

> **Note:** Full implementation details, code references, and rationale
> are in `doc/improvements/archive/` (when archived) or in the trees they
> changed. This file is a summary view.

---

## 1. Per-word Word-by-word style adopted; 62 legacy files rewritten

**Date**: 2026-12-14
**Status**: COMPLETE

Rule 2 of `doc/procedures/story_render.md` now mandates per-word
Devanāgarī `·` glosses for every `**Word-by-word:**` line — each word
carries a grammar tag and a concise sense, compounds are split, and
OCR-damaged words get an intact-phrase roman-IAST gloss marked
`(printed X)` (never invented Devanāgarī, never left empty).

The 62 files that predated the rule and carried roman-IAST phrase
glosses were rewritten in place: 933 Word-by-word line replacements
across anukramanika, astika, pauloma, caitraratha and two sambhava
files, with no other line touched. Verification: all 62 files PASS
`helpers/story_check.py --no-cache`, the full Ādiparva corpus reports
665/665 PASS, and the commit diff over the 62 targets contains only
Word-by-word lines.

Residual (deferred, not part of this item): 328 files still carry
roman semicolon-style or Devanāgarī-phrase-hybrid glosses — filed as
`doc/improvements/proposals/wbw_uniform_rewrite_2026_12_14.md`
(status: deferred).
