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
  logged in `doc/improvements/store/story_quote_repair_20261219.json`.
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
  `doc/improvements/bulk_judge/bulkjudge_sabha_20261219.json` record 242/242 PASS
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

## Shloka store quality (2026-12-19 – 2026-12-20)

Proposal `shloka_store_quality_2026_12_19.md` remains open (S6 pending; S4 executed 2026-12-20);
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
- **S4 (executed 2026-12-20)** — Vana `shloka_chunks`: 12,211 verses ->
  12,301 chunk rows, 0 NULL serving embeddings; `store_check` passes and
  Vana chunk smoke query works.
- **S5** — `helpers/store_check.py` invariant gate wired into
  `make store-qa` (scratch-copy regression verified).
- **S6 (partial)** — freshness restamped; `eval_golden` Adi MRR@10 0.718
  (25/30), Sabha 0.692 (27/30); `sana_query --exact 3.215.1 --parva 3`
  smoke OK; ARCHITECTURE/apparatus_index updated.
- **S6 (executed 2026-12-20)** — freshness ALL FRESH after doc-index rebuild
  and git restamp; `make validate` gates green; golden evals Adi MRR@10
  0.718 (25/30), Sabha 0.692 (27/30). Proposal archived at
  `doc/improvements/archive/tooling/`.
- Follow-up: English saturation remainder (strict census 10,367 prefix
  rows) stays tracked in `pending.md`.

## 6. Apparatus/addenda quality — orphan audit, gates, DB-only contract

**Date**: 2026-12-19
**Status**: COMPLETE (katha section leg stale by prior operator ruling)

Proposal `doc/improvements/proposals/apparatus_addenda_quality_2026_12_19.md`
(now archived at `doc/improvements/archive/tooling/`).

- **S1 parser recovery**: `helpers/apparatus_fresh.py` now handles joint
  commentary headers (`&`, comma, `and` refs), range-less titled
  commentary after a COMMENTARY banner, untitled banner-block prose, and
  banner rubric lines; orphan-line audit at
  `doc/improvements/apparatus_orphan_audit_20261219.md`. Rows after
  refresh: Adi 6,809 (260 chapter / 2,000 spread / 4,549 commentary),
  Sabha 2,694 (103/795/1,796), Vana 7,321 (315/2,190/4,816); granite
  embedding NULL 0. Backup `db-backups/katha_backup.pre-apparatusS1-20261219.db`.
- **S2 completeness gates**: `apparatus_fresh.py --parva N` check mode
  validates chapter count/contiguity, ranges, non-zero spread/commentary,
  embedding coverage and kind-count baseline (`doc/apparatus_baseline.json`,
  `--update-baseline`); wired into `make apparatus-check`,
  `maint-check` and `validate`.
- **S3 DB-only contract**: apparatus remains a DuckDB-derived search
  index, not OKF source; no per-chapter markdown export. Target metadata
  contract `doc/okf/apparatus.v1.json` + generated
  `doc/okf/apparatus_keys.md`; `helpers/validators/apparatus_schema.py`
  validates fixtures (7 tests in `tests/test_apparatus_schema.py`) and all
  16,824 rows (`--validate-store`, wired into `make apparatus-check`).
  Policy documented in `doc/procedures/apparatus_index.md` and
  `doc/okf/validation_layer.md`. Satisfies OKF proposal S3 as well.
- **S4 eval**: `eval_golden.py --apparatus --dedup --golden
  Parvas/eval/katha_golden.json` MRR@10 0.038 (4/41 hit@10, hit@1 1/41),
  matching the pre-S1 backup (no regression); `--rrf` MRR@10 0.167
  (10/41, hit@1 5/41). `embedding_white` stays experimental/non-serving.

## 7. OKF/ontology extensions — schema, citations, ontology, section kinds, edges

**Date**: 2026-12-19
**Status**: COMPLETE (katha refresh completed 2026-12-20: 0 drift, 15,540 citations)

Proposal `doc/improvements/proposals/okf_ontology_extensions_2026_12_19.md`
(now archived at `doc/improvements/archive/tooling/`).

- **S1 provenance/scale**: full 18-parva `PARVA_REGISTRY`/`PARVA_SHORTS`
  in `helpers/parva_io.py`; story/apparatus schema enums updated; optional
  `generated.model`/`pipeline`/`judge`; keys docs regenerated. Backfilled
  104 explicit Pipeline-note models (56 `inception/mercury-3`, 24
  `opencode-go/muse-ember-1.1`, 15 `muse-ember-1.1`, 6
  `subq-savant-1.4`, 3 `opencode-go/beam-contributor`); 803 unknowns left
  unset. Report: `doc/improvements/ingest/okf_backfill_20261219.json`.
- **S2 citations**: optional frontmatter `citations[]` plus
  `helpers/validators/story_citations.py`; backfilled all 907 stories with
  4,270 entries (907 primary + 3,363 claim; no extra quoted entries since
  blockquotes are in-range); recension/unknown refs skipped and counted.
  Static check 7 validates structure semantics/store resolution; sentence-
  final ranged citation regex fix; full citation check 0 errors / 364
  warnings.
- **S3**: already executed — apparatus schema/validator (16,824 rows).
- **S4 ontology**: `doc/okf/ontology.md` + `helpers/validators/ontology.py`
  controlled vocabularies (9 nodes, 8 edges, 12 section kinds, citation
  and apparatus kinds) and roster-drift static check 8.
- **S5 section kinds**: `sections.section_kind` migration/classification in
  `helpers/katha_fresh.py`; `katha_query.py --kind`, output labels, and
  `--stats` kind/other distribution; docs updated.
- **S6 edges**: derived `story_citations` table in katha.duckdb rebuilt by
  `katha_fresh.py` (expected 15,540 distinct edges in pre-refresh check),
  `katha_query.py --citing/--relation` and `master_query.py --citing`
  reverse lookup; tests and docs added.
- **Verification**: 30 unit tests pass; `static_checks.py --full` checks
  1–8 green; `judge_ledger --check` 242 Sabha hashes match (3 ledgers);
  `katha_fresh.py --update` background refresh started 2026-12-19
  (1,819 embeddings queued; final `--check` confirmation follows).

## 8. OKF concept notes — shloka/katha/parva/upaparva modes

**Date**: 2026-12-19
**Status**: COMPLETE

Proposal `doc/improvements/proposals/okf_concept_notes_2026_12_19.md`
(now archived at `doc/improvements/archive/tooling/`).

- **S1**: `doc/okf/concept.v1.json` + generated `doc/okf/concept_keys.md`;
  `helpers/validators/okf_concepts.py` renders 72 deterministic concept notes
  under `doc/okf/concepts/<mode>/<scheme>/<concept>.md` across the four
  repository modes (shloka 10, katha 23, parva 19, upaparva 20) and seven
  schemes (node_type, edge_type, section_kind, citation_kind,
  apparatus_kind, parva, upaparva). Two-way check catches missing, extra,
  duplicate, schema-invalid, and drifted notes; absent directory skips
  silently. `UPAPARVA_REGISTRY` (19 observed slugs: Adi 12, Sabha 7) added
  to `helpers/parva_io.py`; `tests/test_okf_concepts.py` covers roster tie,
  determinism, prune, and drift cases.
- **S2**: `upaparva_names` joins `ROSTER_NAMES` + `doc/okf/ontology.md`
  rosters; static check 9 (`OKF concept notes`) joins `CHECKS`;
  `make okf-concepts` (APPLY=1 emits/prunes) and concept keys-doc check
  wired into `story-qa`; ontology/validation docs updated.
- **Verification**: `static_checks.py --full` checks 1–9 green; concept
  check 72 notes clean; 20 OKF extension/concept tests pass; `make
  okf-concepts` clean.

## 9. Ingest English fidelity and Vana saturation repair (2026-12-20)

Proposal `ingest_english_fidelity_2026_12_20.md` (archived at
`doc/improvements/archive/tooling/`).

- **S1**: `helpers/verse_md.py` owns the shared verse-block join rules;
  `normalize_verses` joins wrapped English continuation lines and
  `render_extract` reuses the same parser. Tests: `test_verse_md.py`.
- **S2**: `ingest_check.english_fidelity` reports exact / prefix /
  md_prefix / divergent / missing_md / multi_marker / colophon_mismatch;
  `english_prefix` is gated once baselined and runs in render preflight and
  the `fresh.py` ingest leg. Tests: `test_ingest_fidelity.py`.
- **S3**: repaired 10,367 Vana prefix rows from the md
  (`store_english_saturation_repair_20261220.json`), regenerated
  `english_folded`, re-embedded, and rebuilt Vana chunks: 13,031 rows,
  0 NULL serving embeddings, store total 29,959. Vana fidelity now
  exact=12,149, prefix=0, divergent=62. `store_check` passes.
- **S4**: adopted `english_prefix=0` in `doc/ingest_baseline.json`;
  `ingest_check --check`, preflight, freshness and `make story-qa` green.
- **Citation checker**: local refs only are range-checked; ellipsis
  snippets may span multiple cited cells. Warnings 364 -> 313; tests
  `test_story_citation.py`.
- **OKF**: upaparva concept notes name their owning parva;
  `UPAPARVA_REGISTRY` is checked against story frontmatter.

## 10. Two-server bge embedding investigation closed (2026-12-30)

Proposal `katha_sana_embed_twoserver_investigation_20261225.md`
(archived at `doc/improvements/archive/tooling/`).

- Two-server round-robin (:8734 `-t3` + :8736 `-t2`, identical
  vectors cosine 1.0) showed no per-file gain in the resonance bulk
  (~9–11 s/file either way; embed calls are mostly single-text and
  query-sequential) and oversubscribed the 4-core host — not adopted
  as the balancing mechanism.
- The embed pipeline was instead optimized demand-side: no alias
  variants, 1200-char queries, per-text parallel POSTs (multi-input
  batches are 4.5x slower in llama.cpp), shared sana/katha embed
  cache. `helpers/resonance_pass.py` now runs single-server
  (`EMBED_URLS = [SQ.HTTP_URL]`, line 79).
- katha_fresh bulk-queue balancing remains possible end-of-arc work;
  no production two-server configuration is kept.

## 11. Parayana audio mirror + per-adhyaya concat (2026-12-31)

Proposal `parayana_audio_2026_12_30.md` (archived at
`doc/improvements/archive/tooling/`).

- **S1–S5**: mirrored 37,750 per-verse Vāgdhenu m4a files from itihasa
  R2 into gitignored `Parvas/<Name>_Parva/parayana/` (Adi 10,961;
  Sabha 4,383; Vana 12,211; Virata 3,482; Udyoga 6,713), then combined
  every adhyāya losslessly with ffmpeg concat `-c copy`: Adi 260,
  Sabha 103, Vana 315, Virata 78, Udyoga 196 adhyāyas. Manifests record
  bytes/sha256/durations; all complete with 0 missing.
- **S6**: `helpers/parayana_query.py` resolves verse/adhyaya/parva
  audio (`--json`, `--play`; `make parayana-query`); `helpers/fresh.py`
  gained the eighth `parayana` leg checking both manifests/files
  against `shlokas.duckdb` counts (fresh in 1.0 s, log
  `logs/fresh_parayana.log`). Audio/manifests stay ignored; no mp3
  transcode and no local GPU/OpenCL synthesis.
