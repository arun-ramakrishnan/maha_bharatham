# maha_bharatham

Embed and study all the parvas of the Mahābhārata.

## Source base

The primary input source is the AI-assisted bilingual **Kumbhakonam
(Southern) study edition** of the Mahābhārata, available at
**https://itihasa.io/mahabharata** (colophon credits Gemini Neon /
itihasa.io). Each parva is downloaded as a facing-page PDF (even pages =
Sanskrit Devanāgarī, odd pages = English, verse-by-verse BORI Critical
Edition collation in the apparatus) under
`/mnt/scratch/sync/Books/Sanskrit/MahaBharatha/`.

This repo builds a searchable study corpus from those PDFs: verses are
parsed into DuckDB (`Parvas/<Name>_Parva/<short>.duckdb`), Sanskrit is
recovered from OCR slices, and every verse is embedded (bge-m3 Q8_0,
served on :8734) for semantic retrieval.

## Query tools (helpers/)

| tool | what it searches |
|---|---|
| `sana_query.py` | source verses (semantic / exact typed-key), per parva |
| `katha_query.py` | our rendered story files (`Parvas/**/stories/*.md`) |
| `doc_query.py` | design + procedure docs (`doc/`), lexical v1 |
| `master_query.py` | federated front door: sana + katha + doc legs together |
| `fresh.py` | composite freshness gate across all legs (`make fresh`) |

Quick start:

```bash
make query Q="Agni's curse"           # source verses (PARVA=N)
make katha-query Q="Uttanka"          # story renders
make master-query Q="Agni's curse"    # all legs at once
make fresh                            # exit 1 if any index stale
make fresh APPLY=1                    # rebuild every stale leg
```

## Design docs

- `doc/design/ARCHITECTURE.md` — pipeline & components
- `doc/design/katha_query.md` — story-render index + federated search design
- `doc/design/search_enhancements.md` — retrieval-quality plan (RRF, chunks, reranker)
- `doc/procedures/parva_parse.md` — ingestion/OCR runbook
- `doc/procedures/story_render.md` — story rendering format & workflow

## Status

- Adi Parva (1–260): fully ingested, Sanskrit recovered, all 10,961 verses
  embedded, chapters 1–6 story backfill complete.
- Sabha Parva (1–103): fully ingested, 4,383 verses embedded, story renders
  pending.
- Git: user-managed (stgit). No agent commits/pushes.
