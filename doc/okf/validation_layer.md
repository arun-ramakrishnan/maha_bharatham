# Validation layer (S1–S4)

Port of the findata-graph OKF validation layer for story renders
(proposal: `doc/improvements/proposals/validation_layer_2026_12_14.md`).
No story files are rewritten by this layer; the frontmatter backfill is a
separate one-off step.

## S1 — story frontmatter schema + keys doc

- `doc/okf/story.v1.json` — JSON Schema (Draft 2020-12) for story
  frontmatter: `type`, `parva`, `upaparva`, `adhyaya`, `verse_start`,
  `verse_end`, `status`, `generated`, `sources`; `additionalProperties:
  false`. `COVERAGE.md` stays frontmatter-free.
- `doc/okf/frontmatter_keys.md` — GENERATED keys table; edit the schema,
  never this file.
- `helpers/validators/frontmatter_schema.py` — parser, validator
  (`--emit-doc` regenerates keys doc, `--check-doc` verifies freshness).
- `helpers/validators/backfill_frontmatter.py` — idempotent backfill. Field
  sources are mechanical only (no prose census):
  - filename → `parva`, `upaparva`, `adhyaya`, `verse_start`, `verse_end`
  - `generated.by` → `render_extract.py/v1`
  - `generated.at` → the file's git first-add author time (creation time of
    the note), rendered as UTC ISO-8601 with a `Z` suffix — the repo standard
  - `sources[0]` → the story markdown itself (`id: story`,
    `resource: Parvas/<Parva>/stories/<file>.md`, `title: <file>.md`); it
    never references scratch or store `.txt` artifacts
  - `status` → `stable` (enum: `draft | stable | deprecated`)

  `--fix-resources` and `--normalize-generated` rewrite existing headers to
  this contract. Applied 2026-12-15: all 665 story files stamped and
  normalized.
- Search pickup: `upaparva` and `adhyaya` are copied onto every row of the
  katha index (`doc/design/katha_query.md` §3a) so `katha_query.py` can scope
  by them, alongside `file` (the full path). The rest of the header is not
  indexed.

## S2 — static checks

`helpers/validators/static_checks.py` implements checks 1–9:

1. frontmatter contract + filename agreement
2. COVERAGE ↔ files sync (✅ file exists + passes `story_check`; pending
   rows have no file; every story file has a row)
3. chain-link integrity (Chain targets resolve)
4. heading discipline (H1 range, per-verse range/parvan, H3 Recension/
   Pipeline notes; no H2 repeated within a file; no Sanskrit speaker line
   as an H2). Both rules were added 2026-12-15 after the katha refresh
   failed to settle: six files of Ādiparva 1.195–1.200 carried speaker
   lines (`## वैशंपायन उवाच।`) as repeated H2s. `normalize_headings.py`
   demotes such lines to blockquotes (23 lines in 12 files fixed).
5. verbatim spot-audit — parses verse blockquotes with shared
   `helpers/story_quotes.py` (also used by `helpers/render_resync.py`)
   and compares against `shlokas.duckdb` cells after marker/whitespace
   normalization. Samples `--spot-sample N` quotes evenly (default 200;
   `0` audits all). Documented printed variants are recorded explicitly
   in `Parvas/<Name>_Parva/story_quote_exceptions.json` and matched only
   when both render and store agree with the manifest. Reports
   `drifted`/`missing` without rewriting.
6. reserved-file rules — every `COVERAGE.md` ends with a newline and has
   consistent pipe-table column counts; no stray files or directories in
   `stories/`; non-`COVERAGE` markdown only.
7. structured citations — semantic checks for story frontmatter
   `citations[]` (OKF S2): range order, one primary matching the file range,
   non-external refs resolve in `shlokas.duckdb`. Schema shape is covered by
   check 1 / `story.v1.json`.
8. ontology rosters — `doc/okf/ontology.md` `<!-- roster: ... -->` blocks,
   story/apparatus schema enums, and the code registries in
   `helpers/validators/ontology.py` + `helpers/parva_io.py` must agree.
9. OKF concept notes — generated `doc/okf/concepts/<mode>/<scheme>/<concept>.md`
   notes tie two-way to the live registries (missing, extra, duplicate,
   schema-invalid or drifted notes fail; absent directory is a silent skip).

Default run is git-dirty scoped; `--full` checks the whole corpus; `--check`
is an alias for the default mode. Unit tests and temp fixtures live in
`tests/test_story_checks.py` (`python3 -m unittest discover -s tests`).

Frontmatter-aware support landed with the backfill:
`validators.frontmatter_schema.strip_frontmatter` is used by the chain/heading
checks, `helpers/story_check.py` checks `**Chain:**` below the YAML block, and
`helpers/story_nav.py` inserts/regenerates Chain after the H1 rather than at
fixed line 2. Legacy heading cleanup ran through
`helpers/validators/normalize_headings.py` (H2/bold Recension/Pipeline notes →
H3; two Parvasaṅgraha files gained factual `### Recension Note` sections from
their header apparatus; `svayamvara_1_215_1-20.md` parvan bracket typo fixed).

## S3 — markdown lint wrapper

`helpers/misc/markdown_lint.py` runs pinned `markdownlint-cli2@0.23.2`
LINT-ONLY (no `--fix`), exits 0 with SKIP when node/npx is absent, and
caches verdicts in `Parvas/database/md_lint_cache.sqlite` keyed by content
hash + config hash + version. `--full` streams raw cli2 output uncached.
Config: `doc/okf/.markdownlint-cli2.jsonc` (doc prose base + Tier-1
stories override: MD018/MD037/MD047/MD056 only). Corpus globs live in the
wrapper argv: `doc/**/*.md`, `Parvas/*/stories/**/*.md`.

First full pass (2026-12-15) drove the corpus clean: 36 story files gained
the missing final newline, two malformed emphasis spans were repaired, and
23 doc-level formatting findings were fixed (bare URLs, fence languages and
blank lines, list indent, emphasis style, code-span space).

## S4 — Makefile wiring

```make
make story-qa               # static_checks + keys-doc check + md-lint (FULL=1 = corpus)
make story-citation-check   # read-only citation/prose consistency (errors block)
make judge-check            # sha256 freshness of bulk-judge verdict ledgers
make store-qa               # store invariant gate (ingest + gloss review)
make validate               # story-check --changed + katha-check + story-qa + citation + judge
make maint-check            # katha-check + store-qa + judge-check + db_maint --check
```

`story-qa` defaults to the dirty scope for static checks and the md-lint
cache; pass `FULL=1` to force full static checks + raw md-lint.

`story-citation-check` (`helpers/story_citation_check.py`) verifies that
Story Analysis / Themes / What comes next citations stay inside the file's
verse range unless explicitly marked `earlier` / `later` / cross-parva, and
that Sanskrit snippets quoted in prose actually appear in the cited store
cells. Findings are warnings by default; only structural errors block the
target. Use `CITATION_JSON=path` to write a dry-run report, or
`CITATION_WARN_ONLY=1` to downgrade errors for exploratory runs.

`judge-check` (`helpers/judge_ledger.py --check`) verifies the sha256 bound
to every bulk-judge verdict against the current story render; the newest
ledger entry for a path wins. An edit after a verdict fails until the file
is re-judged and a newer ledger is recorded. Regenerate with
`helpers/judge_ledger.py --build --stories-dir ... --verdict-dir ... --date ... --out doc/improvements/bulk_judge/bulkjudge_<parva>_<date>.json`.
`JUDGE_WARN_ONLY=1` downgrades to advisory output.

`store-qa` runs `ingest_check --check --gloss-review` plus
`helpers/store_check.py` (the store invariant gate from the store-quality
proposal S5): duplicate keys, adhyaya/verse gaps, required text/embedding/
`page` fields, retired `bori_ce` stays NULL, colophon boilerplate, and
report-only baselines for glued multi-verse cells and remaining short English.

## OKF ontology extensions (2026-12-19)

- `doc/okf/story.v1.json` now carries the full 18-parva enum derived from
  `helpers/parva_io.py:PARVA_REGISTRY` and optional `generated.model`/
  `pipeline`/`judge` provenance plus optional `citations[]` entries
  (`primary|quoted|claim`, optional `recension`/`bori_ce`/`external`).
  `doc/okf/frontmatter_keys.md` was regenerated.
- `helpers/validators/okf_backfill.py` backfilled deterministic metadata
  (no guessed unknowns): 104 story headers got an explicit Pipeline-note
  model slug; 907 got citations (907 primary + 3,363 claim entries,
  preserving ranges; reports in `doc/improvements/ingest/okf_backfill_20261219.json`).
  Existing timestamps and all other bytes are preserved.
- `helpers/validators/ontology.py` holds the controlled vocabularies and
  section classifier; `doc/okf/ontology.md` documents nodes, edges, derived
  `story_citations` ownership, and the gated rosters checked by static
  check 8 (`parva_names` + `upaparva_names` from `helpers/parva_io.py`).
  `helpers/katha_fresh.py` adds `sections.section_kind` and the derived
  `story_citations` table; `katha_query.py --kind/--citing` and
  `master_query.py --citing` expose the filters/lookup.
- **Concept notes** (concept-notes S1/S2): `doc/okf/concept.v1.json` and
  generated `doc/okf/concept_keys.md` define the note contract;
  `helpers/validators/okf_concepts.py` emits 72 deterministic notes under
  `doc/okf/concepts/<mode>/<scheme>/<concept>.md` in the four modes
  `shloka` / `katha` / `parva` / `upaparva` (7 schemes: node/edge/section/
  citation/apparatus/parva/upaparva). `make okf-concepts` checks (APPLY=1
  emits/prunes); static check 9 and `story-qa` gate two-way drift. Notes
  are a rendering; edit the code registries, never the generated files.

## Chapter apparatus metadata contract (DB-only, 2026-12-19)

Chapter apparatus rows (`apparatus` table in `Parvas/database/katha.duckdb`)
are a **DB-derived search index, not OKF source**, and remain DuckDB-only;
there is no per-chapter/per-note markdown export. The target metadata
shape is `doc/okf/apparatus.v1.json` (Draft 2020-12) with generated keys
in `doc/okf/apparatus_keys.md`. `helpers/validators/apparatus_schema.py`
validates JSON records (`--validate-store` checks all 16,824 rows and
`--check-doc` guards the generated keys doc); both are wired into
`make apparatus-check`. The DB stays the serving source of truth under
the single-writer rule.
