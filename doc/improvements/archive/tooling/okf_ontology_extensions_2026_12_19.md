---
title: "OKF/ontology extensions — full parva enum, model provenance, structured citations, addendum schema, section kinds"
status: executed
filed: "2026-12-19"
area: "doc/okf/, helpers/validators/frontmatter_schema.py, helpers/validators/backfill_frontmatter.py, helpers/katha_fresh.py, helpers/katha_query.py"
slices:
  - id: S1
    title: "Scale story frontmatter: full parva enum and model provenance"
    status: executed
  - id: S2
    title: "Add structured verse/BORI citations to story frontmatter"
    status: executed
  - id: S3
    title: "Add apparatus/addendum OKF schema"
    status: executed
  - id: S4
    title: "Create master OKF ontology doc with gated node/edge rosters"
    status: executed
  - id: S5
    title: "Add section_kind to the katha section index and query surface"
    status: executed
  - id: S6
    title: "Derive story-to-verse citation edges for lookup/joins"
    status: executed
---

# OKF/ontology extensions — provenance, citations, addenda, section kinds

**Date:** 2026-12-19 · **Status:** PROPOSED · **Priority:** medium ·
**Area:** `doc/okf/`, `helpers/validators/frontmatter_schema.py`,
`helpers/validators/backfill_frontmatter.py`, `helpers/katha_fresh.py`,
`helpers/katha_query.py`, `helpers/master_query.py`

## Evidence snapshot (2026-12-19)

- `doc/okf/story.v1.json` currently restricts `parva` to
  `["adi", "sabha", "vana"]`; the epic has 18 parvas, so the schema
  breaks on the next parva unless generated from `PARVA_MAP`.
- `generated` requires `by` matching `render_extract.py/v1` and `at`;
  it has no field for the actual authoring model (Ember, Mercury, etc.)
  or judging provenance. Per-file model ids exist only in Pipeline/run
  notes and scratch verdict files.
- `sources` accepts only a self-link to the story markdown; structured
  verse citations and BORI/Kumbhakonam references are prose-only.
- `katha.duckdb` sections table has no section-role/kind column; all
  headings are flat. `apparatus` rows are DuckDB-only and have no OKF
  schema.
- `helpers/validators/static_checks.py` has four checks; there is no
  roster-drift check for an ontology vocabulary.

## S1 — Scale frontmatter and model provenance

1. Replace the hand-coded parva enum with the full 18-parva list derived
   from `PARVA_MAP` (generate schema or keep schema source of truth in
   sync with a check).
2. Add an optional/backfilled provenance field for the authoring model
   and pipeline, e.g. `generated.model` (string enum or free slug) and
   optional `generated.pipeline`/`judge` reference, without breaking
   existing required keys. Document allowed values and null policy.
3. Update `frontmatter_schema.py --emit-doc` and regenerate
   `doc/okf/frontmatter_keys.md`; add schema tests for future parva and
   missing model.
4. Backfill current story headers from each file's Pipeline note /
   judging record; do not guess when unknown (use null/omit and report
   counts).

**Done when:** schema validates Adi/Sabha/Vana and a synthetic future
parva; `frontmatter_keys.md` regenerated and current corpus passes.

**Executed (2026-12-19):** `helpers/parva_io.py` now has full
`PARVA_REGISTRY`/`PARVA_SHORTS` (18 parvas; active `PARVA_MAP` stays
`{1,2,3}`); story and apparatus schema parva enums cover all 18;
optional `generated.model`/`pipeline`/`judge` added; keys doc
regenerated. `helpers/validators/okf_backfill.py` backfilled 104 story
headers with a unique explicit Pipeline-note model (56
`inception/mercury-3`, 24 `opencode-go/muse-ember-1.1`, 15
`muse-ember-1.1`, 6 `subq-savant-1.4`, 3 `opencode-go/beam-contributor`)
and omitted 803 unknowns (637 no Pipeline note, 166 no explicit model);
coverage report `doc/improvements/okf_backfill_20261219.json`.

## S2 — Structured verse and BORI citations

1. Define optional `citations` (or `verse_refs`) on story frontmatter:
   list of objects with `parva`, `adhyaya`, `verse_start`, `verse_end`,
   `kind` (primary range, quoted cross-reference, claim reference) and
   optional `recension`/`bori_ce`.
2. Backfill from blockquote verse tags, Chain ranges, and explicit
   references in Story Analysis/Recension notes where derivable; record
   under coverage counts and leave unknowns explicit.
3. Validator checks every reference resolves to `shlokas` (or marks an
   intentional external/unknown reference); cross-check file range.
4. Keep the existing `sources` contract intact; document how citations
   differ from source files.

**Done when:** backfilled coverage measured, all valid citations resolve,
and schema/validator tests pass.

**Executed (2026-12-19):** optional frontmatter `citations[]` (primary /
quoted / claim, optional recension/bori_ce/external) added to schema;
`helpers/validators/story_citations.py` derives/validates; backfill filled
all 907 story files with 4,270 entries (907 primary, 3,363 claim, 0 quoted
because all blockquotes are inside their own primary range) while
excluding recension-labelled, in-range and unresolved refs (counts in
report); static check 7 validates range order, primary↔file-range match,
and store resolution (`external: true` for documented exceptions).
`story_citation_check.py` now parses sentence-final ranged citations;
checker run: 907 files, 31,708 citations, 0 errors, 364 warnings.

## S3 — Apparatus/addendum OKF schema

1. Add `doc/okf/apparatus.v1.json` (or `addendum.v1.json`) covering:
   `type: addendum`, `kind` (`chapter|spread|commentary`), `parva`,
   `upaparva`, `adhyaya`, `verse_start`, `verse_end`, `title`,
   `recension`, `bori_ce_refs`, `source_page`, `status`, `generated`,
   `sources`.
2. Add generated keys doc and a validator tied to
   `frontmatter_schema.py`; align field names with the apparatus export
   decision in `apparatus_addenda_quality_2026_12_19.md` S3.
3. Add fixture tests for chapter rows with null verse ranges and
   commentary rows with ranges.

**Done when:** schema validates fixtures and docs are generated; either
export path consumes it or the schema is archived as the target contract.

**Executed (2026-12-19):** `doc/okf/apparatus.v1.json` + generated
`doc/okf/apparatus_keys.md`; `helpers/validators/apparatus_schema.py`
validates chapter (null verse ranges), spread/commentary (integer
ranges), and all 16,824 katha.duckdb apparatus rows. The paired
apparatus proposal chose DB-only serving (no note export), so the schema
is the target contract and `--validate-store` enforces it. Seven fixture
tests in `tests/test_apparatus_schema.py`.

## S4 — Master ontology doc and gated rosters

1. Write `doc/okf/ontology.md` (posture: table/field/OKF conventions
   only; no RDF store/OWL/SHACL execution, borrowing the findata-graph
   posture only where it fits).
2. Define node types: `parva`, `upaparva`, `adhyaya`, `verse`,
   `shloka_chunk`, `story`, `story_section`, `apparatus_note`,
   `judge_verdict`.
3. Define edge types: `contains` (parva→upaparva→adhyaya→verse),
   `renders` (story→verse range), `cites`/`quotes` (story→verse/chunk),
   `cross_references` (story→story), `variant_of` (Kumbhakonam↔BORI CE),
   `has_apparatus` (verse/adhyaya→apparatus note), `reviewed_by`
   (story→judge verdict).
4. Put vocabularies in `<!-- roster: ... -->` markers and add a
   `static_checks.py` roster-drift check comparing them with code
   registries; document where live truth lives (code vs docs).

**Done when:** ontology doc exists, rosters match registries, and the
new check passes/fails on a fixture.

**Executed (2026-12-19):** `doc/okf/ontology.md` documents nodes, edges,
derived ownership, and gated rosters; `helpers/validators/ontology.py`
holds the live vocabularies and section classifier; static check 8
compares rosters, schema enums and code registries; fixture tests in
`tests/test_okf_extensions.py`.

## S5 — `section_kind` for katha sections

1. Extend `katha_fresh.py` to classify each section heading into a
   controlled `section_kind`: `storyline`, `translation`,
   `what_happens`, `word_by_word`, `imagery`, `human_moment`,
   `significance`, `story_analysis`, `recension`, `resonance`,
   `pipeline`, `other`.
2. Add `section_kind` column to `sections` rows (with an incremental
   schema migration or `--apply` rebuild after the current refresh);
   keep existing filters working.
3. Update `katha_query.py` (`--kind` filter, output, `--stats`) and
   `master_query.py` where useful; document in `doc/design/katha_query.md`.
4. Rebuild index after the current `katha_fresh --update` completes,
   verify row counts and that every file's sections classify (unknown
   count reported).

**Done when:** all sections have a kind (or explicit `other` with
report), filters work, and `katha_check`/queries pass.

**Executed (2026-12-19):** `katha_fresh.py` adds/migrates
`section_kind`, classifies headings via the ontology vocabulary, reports
`kind_drift`, and `katha_query.py` exposes `--kind`, output labels,
`--stats` distribution/`other` count; docs updated in
`doc/design/katha_query.md`. `katha_fresh.py --update` index refresh was
run on 2026-12-19 (background embedding refresh; final `--check` pending
completion at write time).

## S6 — Derived story↔verse citation edges

1. Build a read-only derived table/view (e.g. `story_citations`) from
   frontmatter citations or blockquotes: `(story_file, section_kind,
   parva, adhyaya, verse_start, verse_end, relation)`.
2. Expose reverse lookup in `katha_query`/`master_query` ("which stories
   quote/analyse this verse?"), with tests and a count sanity check.
3. Keep it rebuildable from source files + store; never treat it as
   hand-edited truth. Document ownership in the ontology doc.

**Done when:** derived edge counts reconcile with blockquote/citation
counts and reverse lookup returns expected stories for sample verses.

**Executed (2026-12-19):** derived `story_citations` table rebuilt by
`katha_fresh.py` build/update and checked for drift (`expected=15540`
distinct edges in the pre-refresh check); frontmatter rows use
`section_kind=NULL` + citation relation, blockquote rows use enclosing
section kind + `quoted`. `katha_query.py --citing/--relation` and
`master_query.py --citing` expose reverse lookup; ontology ownership and
query docs updated; count/edge tests added.
