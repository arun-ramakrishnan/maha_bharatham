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

`helpers/validators/static_checks.py` implements v1 checks 1–4:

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

Default run is git-dirty scoped; `--full` checks the whole corpus; `--check`
is an alias for the default mode. Checks 5–6 (verbatim spot-audit and
reserved-file rules) are deferred per the proposal.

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
make story-qa        # static_checks + keys-doc check + md-lint (FULL=1 = corpus)
make validate        # story-check --changed + katha-check + story-qa
```

`story-qa` defaults to the dirty scope for static checks and the md-lint
cache; pass `FULL=1` to force full static checks + raw md-lint.
