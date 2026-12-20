---
title: "OKF concept notes — shloka/katha/parva/upaparva ontology rosters"
status: executed
filed: "2026-12-19"
area: "doc/okf, helpers/validators, Makefile"
slices:
  - id: S1
    title: "Concept note schema + generator + two-way roster check"
    status: executed
  - id: S2
    title: "Static-check wiring, Make target, and key-doc regeneration"
    status: executed
---

# OKF concept notes — shloka/katha/parva/upaparva ontology rosters

**Date:** 2026-12-19 · **Status:** EXECUTED · **Priority:** medium ·
**Area:** `doc/okf/` (new schema + generated notes),
`helpers/validators/` (generator + static check), `Makefile`

## 1. TL;DR

Render every value of the OKF ontology registries as one OKF Markdown
note under the repository's four modes — `shloka` (canonical verse),
`katha` (story render), `parva` (book), `upaparva` (sub-book):
`doc/okf/concepts/<mode>/<scheme>/<concept>.md`. Gate the rendering
against the registries in both directions. `doc/okf/ontology.md` stays
the normative master; the note set is a machine-readable OKF rendering
for agents and retrieval, never a second source of truth.

## 2. Motivation

- `doc/okf/ontology.md` documents the node/edge model as prose and tables;
  an agent consuming the vault can read story notes but has no per-concept
  surface for the vocabulary (`node_types`, `edge_types`,
  `section_kinds`, `citation_kinds`, `apparatus_kinds`, `parva_names`).
- Static check 8 already guarantees the doc rosters, schema enums and
  code registries agree, so a generated note set can reuse the same
  registries without introducing a third vocabulary.
- Sister project findata-graph landed the same idea on 2026-12-19
  (`okf_concept_notes.md` there, `helpers/misc/okf_concepts.py`): 55 notes
  over edge types, hyperedge families, event types and concept schemes.
  This proposal ports the concept, not the code.

## 3. Evidence snapshot (2026-12-19)

- Registries: `NODE_TYPES` (9), `EDGE_TYPES` (8), `SECTION_KINDS` (12),
  `CITATION_KINDS` (3), `APPARATUS_KINDS` (3) in
  `helpers/validators/ontology.py:14-53`; `PARVA_REGISTRY` /
  `PARVA_SHORTS` (18 parvas) in `helpers/parva_io.py`.
- `UPAPARVA_REGISTRY` (`helpers/parva_io.py`) records the 19 observed
  story slugs for the currently ingested parvas (Adi 12, Sabha 7); it
  joins `ROSTER_NAMES` as `upaparva_names`.
- `ROSTER_NAMES` (`helpers/validators/ontology.py`) is the gated roster
  list; `ontology_roster_failures()`
  (`helpers/validators/static_checks.py`) enforces it against
  `doc/okf/ontology.md` and the schema enums.
- Roster format divergence from findata-graph: sanathanam blocks are
  backticked comma lists (`` `parva`, `upaparva`, … ``), parsed by
  `parse_rosters()` (`helpers/validators/ontology.py:119`) with a
  closing `<!-- /roster: name -->` marker; findata-graph uses bullet
  lists. A shared emitter would need a per-project roster parser, so the
  code stays per-project.
- Node types already name their live anchors (`parva` → `PARVA_REGISTRY`,
  `verse` → `shlokas.duckdb`, `story_section` → `katha.duckdb`,
  `story` → `doc/okf/story.v1.json`), which is exactly the
  `mapped_store`/`source_ref` field pair the notes carry.

## 4. Design

- **Modes and schemes:** every concept is assigned one repository mode:
  `shloka` (canonical verse, structural `contains`, apparatus and
  recension concepts), `katha` (story/section/verdict nodes, narrative
  edges, `section_kind` and `citation_kind`), `parva` (parva node and the
  18 parva names), or `upaparva` (upaparva node and the 19 observed
  upaparva slugs). Schemes: `node_type`, `edge_type`, `section_kind`,
  `citation_kind`, `apparatus_kind`, `parva`, `upaparva`.
- **Schema** `doc/okf/concept.v1.json`: `type: concept`, `mode` (that
  four-value enum), `scheme`, `concept`, `normalized_name`, `permalink`
  `/concepts/<mode>/<scheme>/<concept>`, `tags` (`ontology/concept`,
  `mode/<mode>`, `scheme/<scheme>`), `source_ref`
  (`<module>::<symbol>`), `mapped_store`, optional SKOS-shaped
  `broader`/`narrower`/`related`/`synonyms`, and deterministic
  `generated: {by: okf_concepts.py/v1}` (no timestamp, so repeated emits
  are byte-identical). `additionalProperties: false`.
- **Generator** `helpers/validators/okf_concepts.py`: reads the
  registries (local imports where cycles exist), writes deterministically
  and prunes stale notes; `--check` fails on missing, extra, duplicate or
  schema-invalid notes. Dry-run default, `--apply` emits.
- **Wiring**: the concept schema joins the schema registry used by
  `frontmatter_schema.py`; a `check_okf_concept_notes` entry joins the
  `CHECKS` list in `helpers/validators/static_checks.py:621` (silent skip
  while the generated directory is absent, so a fresh clone stays green);
  `make okf-concepts` checks, `APPLY=1` emits.
- **Location**: `doc/okf/concepts/<mode>/<scheme>/<concept>.md` tracked
  (like the generated `doc/okf/frontmatter_keys.md`), unless the operator
  prefers an untracked operator-local tree.

## 5. Slices

### S1 — schema + generator + two-way check

1. Add `doc/okf/concept.v1.json`.
2. Add `helpers/validators/okf_concepts.py` with the registry reader,
   deterministic emitter/pruner and `check_concept_notes()`.
3. Add `tests/test_okf_concepts.py`: roster tie (note count equals
   registry size), determinism, prune, clean check, missing/extra/
   duplicate/invalid drift, schema validation.

**Done when:** `python3 helpers/validators/okf_concepts.py --apply`
emits one note per registry value and `--check` is clean; tests pass.

### S2 — wiring + Make target

1. Register the concept schema for validation and key-doc emission
   (`doc/okf/concept_keys.md`).
2. Add `check_okf_concept_notes` to `CHECKS` and `okf-concepts` to the
   Makefile help/`.PHONY` (wired into `story-qa`).
3. Add `upaparva_names` to the ontology roster check and regenerate the
   key reference doc.

**Done when:** `make story-qa` passes with the notes present, and the
Makefile-help check agrees.

## 5a. Execution note (2026-12-19)

Executed as specified: `doc/okf/concept.v1.json`, generated
`doc/okf/concept_keys.md`, `helpers/validators/okf_concepts.py`,
`tests/test_okf_concepts.py`, static check 9, `make okf-concepts`
(wired into `story-qa`), and `UPAPARVA_REGISTRY` / `upaparva_names`
roster. Generated 72 notes: `shloka` 10, `katha` 23, `parva` 19,
`upaparva` 20. Archived at `doc/improvements/archive/tooling/`.

## 6. Deliberate non-goals

- No RDF/OWL/Turtle export: no named consumer in the repo, and the
  ontology doc's posture is conventions, not semantic-web runtimes.
- No change to roster parsing or to the registries themselves.
- No Unity Catalog machinery (RDF-as-truth, access-control domains,
  draft/publish UI, MCP endpoint) — those were rejected in the
  findata-graph assessment of 2026-12-19.
- The note set never carries counts or magnitudes; live numbers stay in
  the stores and in generated reports.

## 7. Rollback

Delete the schema, the generator, the test module, the static-check
entry and the Make target, then regenerate the key reference doc.
Generated notes are regenerable at any time.
