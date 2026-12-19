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

---

## 5. Story-quality checks — drift, static gates, citations, judge ledger

**Date**: 2026-12-19
**Status**: COMPLETE (S6 katha leg deliberately stale — see `pending.md`)

Proposal `doc/improvements/proposals/story_quality_checks_2026_12_19.md`
(now archived at `doc/improvements/archive/stories/`) closed with S1–S5
complete and S6 closeout run with one operator-chosen residual.

- **S1 blockquote drift**: shared parser `helpers/story_quotes.py` now
  drives both `helpers/render_resync.py` and static check 5. Repaired 32
  Adi files (139 line-level rewrites plus 3 documented print readings)
  and 2 Sabha files (2.22.18 joined quote; 2.46.52 restored to the
  current store cell with fresh What happens / word-by-word). Eighteen
  raw-OCR store cells were fixed from printed evidence with JSON backups
  in `/mnt/data/tmp/opencode/ad_store_cell_fixes3_20261219.json` and
  logged in `doc/improvements/story_quote_repair_20261219.json`.
  `render_resync` reports Adi exact=9,353 / drifted=0 and Sabha
  exact=4,366 / drifted=0. Documented-print exceptions live in
  `Parvas/<Name>_Parva/story_quote_exceptions.json`.
- **S2 static checks 5–6**: full corpus passes checks 1–6; 9 unit tests
  in `tests/test_story_checks.py` cover good/bad fixtures, marked and
  unmarked quotes, speaker prefixes, exceptions, reserved-file rules and
  spot-audit drift. `make story-qa FULL=1` is green (md-lint included).
- **S3 citations**: `helpers/story_citation_check.py` (read-only) audits
  Story Analysis / Themes / What comes next / character-study citations
  across 907 Adi+Sabha files: 31,656 citations, 1,475 Sanskrit snippets,
  0 errors (~363 advisory warnings). Wired as `make story-citation-check`;
  errors block, warnings do not.
- **S4 judge ledger**: `helpers/judge_ledger.py` and
  `doc/improvements/bulkjudge_sabha_20261219.json` record 242/242 PASS
  verdicts with sha256-at-verdict (35 files with fix/re-judge history).
  `make judge-check` verifies hash freshness; the two S1-repaired Sabha
  files were re-judged PASS and superseded by the newer ledger.
- **S5 wiring**: `make validate` runs story-check --changed, katha-check,
  story-qa, citation-check and judge-check; `make maint-check` runs
  katha-check, store-qa, judge-check and `db_maint --check`. Documented
  in `doc/okf/validation_layer.md` §S4 and `doc/procedures/story_render.md`
  §8. `FULL=1` forces full static/md-lint scope.
- **S6 closeout**: final sweep in
  `/mnt/data/tmp/opencode/story_quality_closeout.log` — grammar
  `story_check` Adi 665/665 PASS and Sabha 242/242 PASS (0 low-coverage
  files), `render_resync` Adi exact 9,353 / drifted 0 and Sabha exact
  4,366 / drifted 0, `story_nav --check` 0 missing / 0 wrong links on
  both parvas, `static_checks --full` all checks pass, citation check exit
  0 (0 errors), `judge_ledger --check` 242 hashes match, `ingest_check`
  no regressions, `db_maint --check` healthy. `katha_fresh.py --check`
  reports new=101, gone=101, changed=164 and the operator chose
  (2026-12-19) to leave the katha index stale, so `make validate` and
  `make maint-check` still stop at `katha-check`. `fresh.py --check`
  also flags sana/doc/git stamps stale (no rebuild needed for sana;
  doc/git restamps pending). Residual details in
  `doc/improvements/pending.md`.

## Shloka store quality — partial execution (2026-12-19)

Proposal `shloka_store_quality_2026_12_19.md` remains open (S4/S6 pending);
executed so far:
- **S1** — 73 missing Sanskrit cells recovered from raw OCR (backup
  `db-backups/shlokas_backup.pre-s1-20261219.db`; log
  `store_sanskrit_repair_20261219.json`). Null count 0 store-wide.
- **S2** — English noise audit; 13 boilerplate tails trimmed, 934 short Vana
  cells saturated from md (log `store_english_repair_20261219.json`).
- **Gloss+dup cleanup** — 15 glyph fixes, 5 wholesale EN↔SK recoveries,
  3.215.1–5 dup restored (log `store_gloss_dup_repair_20261219.json`);
  gloss mismatches 23→3 (documented dispositions).
- **S3** — `page` backfilled 100% from OCR marker pages; `bori_ce`
  backfilled then **retired** by operator decision (unverifiable
  assignments); `store_check` gates both (log
  `store_metadata_backfill_20261219.json`).
- **S5** — `helpers/store_check.py` invariant gate wired into
  `make store-qa` (scratch-copy regression verified).
- **S6 (partial)** — freshness restamped; `eval_golden` Adi MRR@10 0.718
  (25/30), Sabha 0.692 (27/30); `sana_query --exact 3.215.1 --parva 3`
  smoke OK; ARCHITECTURE/apparatus_index updated.
- Pending: **S4** Vana `shloka_chunks`; saturation remainder (10,372 rows,
  `pending.md`); archive this proposal at S6 completion.
