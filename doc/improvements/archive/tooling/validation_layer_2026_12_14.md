---
title: "Validation layer — OKF frontmatter, static checks, md-lint (port from findata-graph)"
status: executed
filed: "2026-12-14"
area: "doc/okf/, helpers/validators/, helpers/misc/markdown_lint.py, Makefile"
slices:
  - id: S1
    title: "OKF story frontmatter schema + keys doc + backfill (666 files)"
    status: executed 2026-12-15
  - id: S2
    title: "static_checks v1 (frontmatter contract, COVERAGE sync, chain links, headings)"
    status: executed 2026-12-15
  - id: S3
    title: "markdown-lint wrapper + Tier-1 stories override"
    status: executed 2026-12-15
  - id: S4
    title: "Makefile story-qa/validate wiring + docs"
    status: executed 2026-12-15
---

# Validation layer — OKF frontmatter, static checks, md-lint (port from findata-graph)

**Date:** 2026-12-14 · **Status:** DEFERRED ·
**Author:** Agent analysis (user-directed, m06562) ·
**Priority:** deferred until Ādiparva wrap-up completes ·
**Builds on:** findata-graph OKF stack
(`doc/okf/*.v1.json`, `helpers/validators/{frontmatter_schema,verify_notes,static_checks}.py`,
`helpers/misc/markdown_lint.py`) and sanathanam's existing
`helpers/story_check.py` + `helpers/katha_fresh.py` gates.

## Update 2026-12-15 — EXECUTED (S1–S4)

All four slices were built and wired on 2026-12-15:

- **S1** `doc/okf/story.v1.json` + `frontmatter_keys.md` (emitted by
  `frontmatter_schema.py --emit-doc`) + `doc/okf/validation_layer.md`;
  `backfill_frontmatter.py` wrote the header on all 665 story files
  (type/parva/upaparva/adhyaya/verse_start/verse_end/status/generated/
  sources; sources[0] names the story markdown itself) and owns
  `--normalize-generated` (git first-add author time, UTC ISO `Z`).
- **S2** `helpers/validators/static_checks.py` (frontmatter contract,
  COVERAGE sync, chain links, note-heading levels, lint overlap) with
  `--full` corpus mode; `normalize_headings.py` demoted the note
  headings (Pipeline/Recension) to H3.
- **S3** `helpers/misc/markdown_lint.py` (pinned markdownlint-cli2,
  cache sidecar) with a Tier-1 stories override.
- **S4** `make story-qa` / `make validate` targets; `make story-qa
  FULL=1` green on 2026-12-15.
- Bonus: `katha_fresh.py` promotes `upaparva`/`adhyaya` onto every
  `sections` row, so the search legs can query them (findata's
  doc_type/sector pattern).

Headers landed in the `bulk_meta` stgit patch; the tooling in
`okf_ontology`.

## 1. Motivation

sanathanam today has **no validation layer outside the story gates**
(`katha_check`/`story_check`/story judge). Per the user (m06562, 2026-12-14):

> "we are completely missing any layer outside of katha_check/story judge.
> It shud cover things like our story markdown, coverage.md and others."

findata-graph already ships three mechanisms worth porting:

| findata-graph component | sanathanam equivalent needed |
|---|---|
| OKF v0.2 frontmatter (provenance/trust/lifecycle) + JSON-Schemas + generated keys doc | none — story files carry zero frontmatter; provenance lives only in prose Pipeline Notes |
| `static_checks.py` (`check_*` findings-list pattern, dirty-scope, ~25 checks riding `make qa`) | none — ad-hoc shell probes only |
| `markdown_lint.py` (pinned markdownlint-cli2, lint-only, cache sidecar, Tier-1 override) | none — no md-lint at all |

## 2. Design

### 2.1 OKF frontmatter for story files (`doc/okf/story.v1.json`)

```yaml
---
type: story
parva: adi            # adi | sabha | ... (PARVA_MAP keys)
upaparva: svayamvara  # prefix-derived
adhyaya: 202
verse_start: 41
verse_end: 41
status: stable        # draft | stable | deprecated (OKF §5.4; absent = stable)
generated:
  by: render_extract.py/v1 + <model-id>   # who produced the prose layer
  at: 2026-12-14T18:53:51+05:30
sources:              # provenance anchors (OKF §5.1)
  - id: store202
    resource: /Parvas/Adi_Parva/store202.txt
    title: store202.txt (Kumbhakonam study edition cells)
  - id: a202_41-41
    resource: /mnt/data/tmp/opencode/render260/a202_41-41.txt   # extract (gitignored; resource may point into a committed copy instead)
---
```

Deliberate deviations from OKF §11 (same posture as findata-graph §3.3):
`additionalProperties: false`, the listed keys required. `stale_after` NOT
adopted (stories don't decay on a clock; status + generated.at suffice).

A `frontmatter_keys.md` generated doc rides `--emit-doc` (edit schema, never
the doc). Backfill: one-off stamping of all 666 files from
filename + COVERAGE row + Pipeline-Note census (writer: small helper; idempotent).

COVERAGE.md: stays frontmatter-free as the reserved **index/log** file (OKF
§8/§9 spirit) — its own structure is checked by a dedicated check, not a schema.

### 2.2 static_checks (`helpers/validators/static_checks.py`)

findata-graph pattern: `check_*()` functions returning findings lists;
`--check` exits nonzero on findings; scoped runs via git porcelain dirty-scope.
Checks to implement:

1. **frontmatter contract** — every `Parvas/*/stories/*.md` (except COVERAGE.md)
   parses, passes `story.v1.json`, and its frontmatter agrees with the filename
   (parva/adhyaya/verse_start/verse_end == stem) — the verify_notes
   normalized_name==filename rule, adapted.
2. **COVERAGE ↔ files sync** — every COVERAGE row's File exists; every story
   file has a COVERAGE row; status column (✅/⏳) flips only when the row's
   file passes `story_check` (mechanical-gate doctrine: COVERAGE never flips
   by hand).
3. **chain-link integrity** — every `> **Chain:**` prev/next target that is
   not `#` resolves to an existing file; pending rows never produce dead links.
4. **heading discipline** — H1 title format, per-verse `## N.a.v [Parvan]`
   headings with the right parva name, ### Recension/Pipeline notes.
5. **verbatim spot-audit** — sample N blockquotes per run against store cells
   (full audit stays in story_check/judge; this catches drift cheaply).
6. **reserved-file rules** — COVERAGE.md ends with newline, table column
   counts consistent (MD056 class), no stray files in stories/.

### 2.3 md-lint (`helpers/misc/markdown_lint.py`)

Port of the findata-graph wrapper: pinned markdownlint-cli2, LINT-ONLY (no
--fix — stories are generator/co-owned), Node-SKIP convention (exit 0), cache
sidecar keyed by content+config hash. Config corpus globs live in the wrapper
argv (never in the jsonc — cli2 unions config globs with explicit arguments).
Config: doc base tuned for wrapped-prose markdown (fixer-unsafe rules OFF:
MD004/MD013/MD022/MD029/MD032/MD036/MD033/MD060), plus a
`Parvas/*/stories/**/*.md` Tier-1 override (defect-only: MD018, MD037, MD047,
MD056).

### 2.4 Makefile wiring

```make
story-qa:          ## static checks + frontmatter contract + md-lint (fast, dirty-scope capable)
validate:          ## story-check --changed + katha-check + story-qa (the full pre-commit gate)
```

`story-qa` rides the existing preflight chain (`ingest-check preflight
story-check`); `make qa` equivalent = `make validate`.

## 3. Effort & sequencing

| Step | Effort | Notes |
|---|---|---|
| schema + keys doc + validator | ~2h | port frontmatter_schema.py trimmed |
| backfill frontmatter (666 files) | ~1h | from COVERAGE + Pipeline Note census |
| static_checks v1 (checks 1–4) | ~3h | checks 5–6 after first gate run |
| md-lint wrapper + config | ~1h | near-verbatim port |
| Makefile + docs | ~30m | ARCHITECTURE.md §1 row + procedures note |

Total ≈ one session. **Sequencing: after Ādiparva wrap-up** (judge gate →
COVERAGE flips → story_nav → katha_fresh → operator commit) so the backfill
stamps the *final* prose renders and `generated.by` carries the real model id
per file.

## 4. Open questions

1. `generated.by` granularity — per-file model id vs per-arc batch stamp?
   (Per-file is the honest record for the mixed-model 201–260 arc; per-arc is
   simpler for 1.1–1.200.)
2. Should extracts (`a*.txt`) be committed so `sources[]` resource paths are
   stable? Currently gitignored scratch under `/mnt/data/tmp/opencode/render*/`.
3. Do COVERAGE ⏳→✅ flips start riding `validate` automatically (a flip attempt
   with a failing story_check is an error)?
4. Ontology edges (katha.duckdb section nodes ↔ story files): in scope now or
   deferred to the scale-out? findata-graph's `cited_in` analog would be
   story→store-verse edges derived from frontmatter + blockquotes.
