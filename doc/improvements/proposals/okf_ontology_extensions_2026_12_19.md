---
title: "OKF/ontology extensions — full parva enum, model provenance, structured citations, addendum schema, section kinds"
status: proposed
filed: "2026-12-19"
area: "doc/okf/, helpers/validators/frontmatter_schema.py, helpers/validators/backfill_frontmatter.py, helpers/katha_fresh.py, helpers/katha_query.py"
slices:
  - id: S1
    title: "Scale story frontmatter: full parva enum and model provenance"
    status: proposed
  - id: S2
    title: "Add structured verse/BORI citations to story frontmatter"
    status: proposed
  - id: S3
    title: "Add apparatus/addendum OKF schema"
    status: proposed
  - id: S4
    title: "Create master OKF ontology doc with gated node/edge rosters"
    status: proposed
  - id: S5
    title: "Add section_kind to the katha section index and query surface"
    status: proposed
  - id: S6
    title: "Derive story-to-verse citation edges for lookup/joins"
    status: proposed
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
