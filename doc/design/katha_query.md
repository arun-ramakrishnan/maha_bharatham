# katha_query — searching our own story renders

Status: implemented 2026-12-07 (helpers/katha_query.py, helpers/katha_fresh.py,
helpers/master_query.py, helpers/doc_query.py, helpers/fresh.py). See §5b for
the federated front door + composite freshness gate.

## 1. Problem

`sana_query` searches the canonical source (verses in `adi.duckdb` / `sabha.duckdb`).
Our rendered stories (`Parvas/**/stories/*.md`) contain a second body of knowledge:
narrative prose, Story Analysis, BORI CE apparatus, cross-reference notes — none of
which exists verbatim in the source. There is currently no way to search it.

Use cases:
- While writing story N, find earlier stories that already discuss a theme or
  incident (e.g., "Agni's curse pays off" → `1.5.31–36`).
- Verify our own commentary is consistent (does some story reference a payoff
  that was never rendered?).
- Search the "interpretation lens" on demand, independently of the source lens.

## 2. What gets indexed

- Input: every `stories/*.md` under `Parvas/` (currently Adi only; Sabha later).
- Unit of indexing: **section**, not file. Files have consistent structure
  (header block, Storyline, per-verse sections with `What happens` /
  `Word-by-word` / `Craft` / `The human moment` / `Significance`, Story Analysis,
  Recension note, Embedding resonances, Pipeline note). One row per markdown
  heading (##-level section), with the section text.
- Columns in `katha.duckdb`:

  | column | type | source |
  |---|---|---|
  | parva | INTEGER | filename/heading parse (`[Anukramaṇikāparva]` etc.) |
  | file | VARCHAR | relative path under Parvas/ |
  | heading | VARCHAR | markdown heading text |
  | verse_range | VARCHAR | e.g. `1.1.261–280` parsed from first heading |
  | text | VARCHAR | full section body |
  | embedding | FLOAT[] | bge-m3 Q8_0 @ :8734 |

- Skip: title-only headings, `![[]]` images, empty sections.

## 3. CLI

`helpers/katha_query.py` (mirrors `sana_query.py` conventions):

```
python3 helpers/katha_query.py "Agni's curse"          # semantic (default)
python3 helpers/katha_query.py "curse" --exact         # substring/word
python3 helpers/katha_query.py --list                  # index contents (files + sections)
python3 helpers/katha_query.py --stats                 # row counts, coverage
python3 helpers/katha_query.py --parva 1               # filter by parva
python3 helpers/katha_query.py --rebuild               # rebuild index (long)
python3 helpers/katha_query.py --check                 # staleness check, exit 1 if stale
```

Output: ranked hits with `file:heading`, verse_range, similarity, and (optionally)
a text excerpt via `--expand`.

## 4. Rebuild / freshness

- `make katha-fresh` → rebuild index (stamp: max mtime of input files).
- `--check` compares stamp; refuses `--apply` in a worktree behind the shared
  index (same guard philosophy as `sana_fresh`; though katha is per-repo, so
  main-tree only — no shared index coordination needed).
- Embedding call: reuse the server (bge-m3 Q8_0 @ :8734), BATCH=32,
  REQUEST_TIMEOUT=60, `ORDER BY rowid` (the Sabhā lesson), streaming per-batch
  checkpoints.

## 5. Integration

- Makefile targets: `katha-fresh`, `katha-query`, `katha-check`.
- `.gitignore`: `Parvas/katha.duckdb`.
- Docs: add to `doc/design/ARCHITECTURE.md` search-surfaces table.

## 5b. Federated front door (master_query) — adapted from findata-graph

The findata-graph repo runs one **master_query.py** that fans out to all
indexes (doc, script, convo, git, note, memory, gate, company) and groups
results by leg with rank-RRF scoring; `--flat` gives a single ranked list,
`--age-guard N` skips stale legs, `--legs` selects. We should adopt the
**pattern**, scaled to our corpus — not the full machinery.

Sanaathanam legs (v1):
- `sana` — source verses (helpers/sana_query.py + sana_fresh) — exists.
- `katha` — story renders (this proposal) — to build.
- `doc` — doc/design + doc/procedures (tiny leg; **duckdb** index — our
  standard engine, not sqlite; `doc_index(path, line_no, line_text)` +
  optional `embedding FLOAT[]` for semantic v1.1; lexical via ILIKE for v1).
- `script` — optional later (helpers/**, Makefile, tests).
- `git` — landed-WHY leg (added 2026-12-07): LIVE `git log` term-overlap
  (subject ×2 + body), no index — 9 commits don't justify findata's
  `git_search.db` embed machinery; port that only when history grows
  past ~100 commits. Always fresh by construction; `--stats` reports
  `live`.

New artifacts (implemented 2026-12-07):
- `helpers/katha_query.py` + `helpers/katha_fresh.py` — story-render index
  (`Parvas/katha.duckdb`, `sections` table; `--check`/`--apply`).
- `helpers/doc_query.py` + doc leg — `Parvas/doc_index.duckdb`
  (`doc_index(path, line_no, line_text)`, lexical ILIKE v1; optional
  `embedding FLOAT[]` for semantic v1.1).
- `helpers/master_query.py` — fans out, groups by leg, prints ranked hits
  with leg tags; `--flat`, `--legs`, `--limit`, `--parva`, `--exact`,
  `--age-guard N`, `--stats`, `--fresh`.
- `helpers/fresh.py` — composite freshness gate; `--check` (exit 1 if any
  leg stale/missing), `--apply` rebuilds stale legs (sana attach+embed per
  parva → katha rebuild → doc rebuild). Main-tree-only APPLY is an
  operational rule (no shared index), enforced by the single-writer lock
  refusal in each leg rebuild.
- Makefile: `katha-fresh`, `katha-check`, `katha-query`, `doc-fresh`,
  `doc-query`, `master-query`, `fresh`, `fresh APPLY=1`.

Explicitly NOT copied: TUI lanes (make search-tui), `--kinds` taxonomy,
per-leg history stores, gate_report legs. If a leg later needs RRF, we add
it inside master_query only.

## 6. Open questions

1. Should the index also cover `doc/design/*` and procedure docs, or stay
   stories-only? (Proposal: stories-only v1; docs already have `doc_query`.)
2. Exact-search fallback: use DuckDB `strpos`/ILIKE, or an FTS extension?
   (Proposal: ILIKE on `text` for v1 — volume is tiny; upgrade later if needed.)
3. Should `katha_query --rebuild` also emit per-section embeddings for the
   *Sabha* stories once those exist? (Proposal: yes — single `--parva`
   switch, same code path.)

## 7. Out of scope (v1)

- Cross-repo search (findata-graph) — no.
- Indexing the source PDFs/verses — that's `sana_query`'s job.
- Auto-refresh on story write — explicit `--rebuild`/`make katha-fresh` only.
