<!-- markdownlint-disable MD041 -- first line is intentionally bold metadata, not a heading -->

**Generated**: 2026-12-16
**Total completed**: 4 items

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
`doc/improvements/archive/stories/wbw_uniform_rewrite_2026_12_14.md`;
executed 2026-12-15, see entries 2–3.

---

## 2. Word-by-word v3 rewrite: the last 314 legacy files

**Date**: 2026-12-15
**Status**: COMPLETE

The grammar audit had fenced off 314 files (sambhava 148 plus
arjunavanavasa, viduragamanarajyalabha, khandavadaha, svayamvara,
caitraratha, anukramanika and the keeper-tail files) whose
Word-by-word lines were bare `word (English sense)` pairs with no
grammar tags — the pattern audit had counted them compliant on
Devanāgarī alone. They now carry the per-word `·`-gloss format: 3,981
Word-by-word line pairs in the `stories` stgit patch (314 files, 3,992
changed-line pairs), every file PASS `helpers/story_check.py`.

Full-corpus grammar audit re-run (2026-12-15 23:06, cache tag 5):
665/665 PASS, coverage 99.4% (v4 baseline 71.6%), agree-of-parsed
99.21% (98.95%); residual 53 label-edit mismatches in 30 files plus
one missed file (sambhava_1_174_21-31, 11 lines) — closed by the
label-fix pass (entry 4).

Proposal:
`doc/improvements/archive/stories/wbw_uniform_rewrite_2026_12_14.md`
(status: executed).

---

## 3. Story validation layer — OKF frontmatter, static checks, md-lint

**Date**: 2026-12-15
**Status**: COMPLETE

findata-graph's validation stack, ported: `doc/okf/story.v1.json` +
`frontmatter_keys.md` + `validation_layer.md`,
`helpers/validators/{frontmatter_schema,static_checks,backfill_frontmatter,normalize_headings}.py`,
`helpers/misc/markdown_lint.py` and `make story-qa` / `make validate`
targets. All 665 story files carry an OKF header
(type/parva/upaparva/adhyaya/verse_start/verse_end/status/generated/
sources; sources[0] names the story markdown itself);
`make story-qa FULL=1` green (2026-12-15). The katha refresh schema now
promotes `upaparva`/`adhyaya` onto every `sections` row so the search
legs can query them.

Headers landed in the `bulk_meta` stgit patch; tooling and docs in
`okf_ontology`. Proposal:
`doc/improvements/archive/tooling/validation_layer_2026_12_14.md`
(status: executed).

---

## 4. Grammar label-fix pass: 53 → 15 mismatches, missed file rewritten

**Date**: 2026-12-16
**Status**: COMPLETE

The 53 label-edit mismatches in 30 files (triage of the 2026-12-15
23:06 audit) were cleared by four parallel fix lanes, plus a full v3
rewrite of sambhava_1_174_21-31 — the one file below the 90% coverage
gate (0.0% → 100.0%, 160 tagged items, five printed-corrupt forms
marked). Every fix was verse-first: the translation and Sanskrit
context judge the label, the parser serves as reference. Typical
corrections: reduplicated perfects mislabelled aorist (ददौ, जगाम, आप,
मुमोच), luṅ aorists mislabelled imperfect (अगमत्, अगात्), deliberative
loṭ forms (करवाम, वसाम, गच्छाम, नृत्याव), liṭ 2 sg. (वेत्थ, आत्थ),
case/number agreement fixes (महाबाहून् acc. pl., भक्ष्यमाणा sg. f.,
जीवति locative, शङ्खचक्रगदाधरः nom.), and इयात् retagged as the Epic
narrative-potential optative of √इ.

Post-pass triage (2026-12-16 07:56): 106,497 scored tokens — coverage
99.4%, agree-of-parsed 99.25%, coverage_gate 0 files,
legacy_weak_render 0. The remaining 15 mismatches in 13 files were all
verse-proven parser-lexicon gaps (स्त्रिया/तस्या Epic genitives,
वारो/यो sandhi forms, रिरंसू desiderative sg., दुष्कृतिनः gen. pl.,
निमित्तकृतम् nom. n., …); recorded the same day as 13 new
`grammar_audit_limitations.json` v2 entries (12
dictionary_paradigm_homograph, 1 parser_tag_gap; record now 197 keys /
673 tokens). Final triage: 0 mismatches, 0 label-edit candidates.
