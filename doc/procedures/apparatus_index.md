# Apparatus index (editorial prose leg)

The verse stores (`shlokas`, `shloka_chunks`) carry only translated verse
text. (Store metadata policy: `page` backfilled per verse, `bori_ce`
retired — see `ARCHITECTURE.md` §2 and `helpers/store_check.py`.) Around the verses the printed source carries **editorial apparatus**:
chapter titles + introductions, per-spread plot summaries
(`1.8.4–6 (Title): prose…`), and critical-edition commentary notes. These
answer story-unit queries ("which upaparva has the Sukanyā tale?",
"cross-reference for the snake-speech") that no verse-derived table can
carry. This procedure owns that corpus: parse → apply → embed → serve.

> **Delegation:** if this runbook's work is delegated to subagents, the
> max-2 keep-alive discipline applies (canonical wording:
> `story_render.md` §8.2).

## Store shape

Table `apparatus` in `Parvas/database/katha.duckdb` (NOT a new DB — katha_fresh
rebuilds only `sections`, so apparatus survives story rebuilds):

```text
parva INT, kind TEXT,          -- chapter | spread | commentary
adhyaya INT, verse_lo INT, verse_hi INT,
upaparva TEXT, title TEXT, text TEXT,
embedding_granite FLOAT[384]   -- granite-embedding-97M-r2 via :8733
```

Granite is the ONLY apparatus model (operator ruling 2026-12-08): apparatus
rows are long editorial prose where bge-m3's 1024-d model ran at
~0.2–0.4 rows/s on this 4-core box. The legacy bge `embedding FLOAT[1024]`
column was dropped on 2026-12-08 (backup:
`db-backups/katha_backup.pre-bge-drop.db`). Verse/katha/doc legs
remain on bge-m3 (:8734); serving pairs each leg with its own model's
query vector, so nothing else was re-embedded.

Parsed from `Parvas/<X>_Parva/<x>_parva_pdftotext.txt` by
`helpers/apparatus_fresh.py`. Adi baseline: 260 chapter rows + 2,000
spread summaries + 4,525 commentary rows = 6,785; upaparva banner
detection from `PARVA I: … — ADHYĀYA N` headers (19 upaparvas).

## Runbook

```bash
Q=".venv/bin/python3 helpers"
$Q/apparatus_fresh.py --parva 3        # DEFAULT = check: counts + samples, NO writes
$Q/apparatus_fresh.py --parva 3 --apply     # upsert rows (embeddings carried by natural key)
$Q/apparatus_fresh.py --parva 3 --embed                # NULL-only, resumable (granite :8733)
```

There is no `--check` flag — bare invocation IS check mode; only
`--apply`/`--embed` write. New parva first needs its name stem in
`apparatus_fresh.discover_raw`'s `roman` map (currently 1: adi,
2: sabha, 3: vana).

- **Bare check mode before `--apply`, always** — layout drift in a new parva's
  pdftotext changes the line grammar; check prints orphan-line count +
  samples so drift is visible before rows land.
- **Embedding is the only server work** — length-aware packing is
  mandatory: apparatus texts are paragraphs (Adi median 422 chars, p90
  1,614, max 3,114 — ~3× verse cost). `--embed` packs ≤32 rows AND
  ≤16,000 chars per POST, timeout 300 s, granite :8733. Measured
  2026-12-08: granite 2.2–7.7 rows/s (bge had been 0.2–0.4 rows/s);
  `--concurrency 2` gives no gain (server saturated), so one POST in
  flight is the default. One embed job at a time (see memory law);
  verse embeds queue behind it.
- **Rowids never cached across packs** — embed targets are natural keys;
  rowids are re-resolved fresh inside the same per-pack transaction as
  their updates. DuckDB UPDATE is internally delete+append and CHECKPOINT
  compaction reorganizes row groups, so a rowid snapshot goes stale
  mid-run and later `UPDATE … WHERE rowid = ?` silently match zero rows
  (bit twice: Sabha 2026-12-07, apparatus 2026-12-08 — both logged
  "done" while a contiguous low-rowid block stayed NULL). Chapter rows
  carry NULL verse ranges, so `= ?`/`IN` equality silently misses them
  too — joins use `IS NOT DISTINCT FROM`.
- **Census, not counter** — every `--embed` run ends with
  `count(embedding_granite)` from the store ("census verified 0 NULL" or a NULL
  sample); the loop's own tally counts attempts and has lied twice.
- **Re-apply safety**: `--apply` on an applied parva is a PER-PARVA
  replace — it deletes and re-inserts only that parva's rows, carrying
  embeddings by natural key (Python-side, so the NULL verse ranges of
  chapter rows carry too); other parvas are untouched (the original
  unscoped `DELETE` would have wiped every other parva — fixed before
  Vana's apply). Rows carry a stable table-global `id INTEGER`
  (next = MAX(id)+1, never reused) that embed_rows keys on instead of
  rowid.

## Serving

`master_query.py` federates it as its own leg (`--legs sana,apparatus,…`,
default on; `--no-apparatus` to drop). That leg fuses granite cosine
(max over alias variants) with a folded, idf-weighted lexical leg via
RRF (k=60, `wlex` default 2.0), dedupes by (parva, adhyaya), and tags
hits with the passage's chapter-row title. `sana_query.py` shows a
top-3 "apparatus context" block under verse hits (cosine-only, raw
granite; `--no-apparatus` disables). The leg skips with a note when
katha.duckdb is writer-locked — never blocks verse serving.

`embedding_white` (PCA-whitened derivative, `helpers/whiten_apparatus.py`)
exists in the store + `bench_data/whitening/apparatus_whitening.npz` as experiment
infrastructure only — **no serving leg reads it** (measured worse
under fusion and on named queries; design §8). Re-running
`whiten_apparatus.py --apply` after an embed pass is optional and
only needed to keep the experimental column fresh.

## Eval

`helpers/eval_golden.py --apparatus` scores this leg against
`Parvas/eval/katha_golden.json` (41 name-free paraphrases; anchors are
`[parva, kind, adhyaya, verse_lo]`). Cosine-only by default; `--rrf`
adds the lexical leg at the serving weight (`--wlex 2.0`), `--lex`
runs lexical alone, `--dedup` mirrors the serving leg's one-row-per-
(parva, adhyaya) rule.

Two metrics, because rows overlap: **strict** (the exact row in the
top 10) and **adhyaya±N** (`--window 1`: any chapter / spread /
commentary row in the same parva within one adhyaya — the same
passage reached through a different row is not a miss).

Baseline (2026-12-09, granite-384, 41 queries, live store): plain
cosine + dedup strict MRR@10 0.038 (4/41), adhyaya±1 0.293 (24/41);
lexical alone (folded+idf) + dedup 0.220 / 0.462; serving config
`--rrf --dedup` (folded+idf lexical, wlex 2.0) strict 0.167 (10/41),
adhyaya±1 0.565 (37/41, hit@1 18/41, hit@3 27/41).
Name-free paraphrase is a deliberately hard regime — the lexical leg
and real queries carry names. Re-run after any model, pooling, or
parser change; the golden set is append-only so numbers stay
comparable. Score-space experiments (mean-centering, PCA whitening
via `--whiten` / `--column embedding_white`, chapter prior,
prefer-chapter) and all decisions are recorded in
`doc/design/search_enhancements.md` §7–8.

A/B on the Adi subset (6 queries; the only parva where the backup still
holds bge apparatus vectors, 6,785 rows): strict 0/6 for both models
with adhyaya±1 granite MRR 0.667 (hit@1 3/6, hit@3 5/6) vs bge 0.565
(hit@1 2/6, hit@3 4/6) — the granite swap did not cost retrieval
quality on the one like-for-like sample available. Chapter rows are
never the exact top hit in either model; the right passage surfaces
through its spread rows, which is why ±N adhyaya is the honest metric.

## Known gaps

- Folding is English-only (`fold()` NFD-strip destroys Devanagari
  matras); `sanskrit` stays exact-match in the lexical leg.
- A pre-granite backup (`db-backups/katha_backup.pre-bge-drop.db`)
  still carries the dropped bge `embedding` column for Adi (6,785 rows)
  and 598 Vana rows — the only surviving bge apparatus vectors, kept for
  A/B on the Adi subset.

## Completeness gates (S2, 2026-12-19)

`apparatus_fresh.py --parva N` (check mode, no writes) asserts: chapter
rows == adhyaya count and contiguous; spread/commentary non-zero; valid
verse ranges; `embedding_granite` NULL == 0 (skipped when the DB is
locked); kind counts do not regress against `doc/apparatus_baseline.json`.
Exit 1 on any failure. Wired into `make apparatus-check`, hence
`make maint-check` and `make validate`. Expected counts (2026-12-19
baseline): Adi 6,809 (260/2,000/4,549), Sabha 2,694 (103/795/1,796),
Vana 7,321 (315/2,190/4,816). Refresh the baseline only after a reviewed
parser change: `apparatus_fresh.py --parva N --update-baseline`.
Orphan-line classification lives in
`doc/improvements/apparatus_orphan_audit_20261219.md`.

Metadata contract (S3/S4, 2026-12-19): the apparatus table is a derived
search index, not an OKF source tree, and stays DuckDB-only — there is
no per-chapter/per-note markdown export (it would duplicate 16,824 rows
and drift from the single writer). The target metadata shape lives in
`doc/okf/apparatus.v1.json` with generated keys in
`doc/okf/apparatus_keys.md`; `helpers/validators/apparatus_schema.py
--validate-store` checks every row, and `--check-doc` guards the keys
doc. Both run inside `make apparatus-check`. See
`doc/okf/validation_layer.md` for the DB-only policy.

## Backup + maintenance

Active stores live in `Parvas/database/` (katha, shlokas, doc_index).

- `make snapshot` — zstd recovery points for all three stores into
  repo-root `db-backups/` (gitignored, findata-style) + timestamped
  `history/` (keep 3), verified (`helpers/backup_stores.py --out
  db-backups --keep 3 --verify`).
- `make maint` — `helpers/db_maint.py` (per-store dead-block census →
  CHECKPOINT + VACUUM + ANALYZE → re-census; locked stores skipped,
  never blocked on) then `make snapshot`. Dead-space warn threshold:
  >= 20 MB AND >= 10% of file (post-maint breach exits 1 and points at
  a swap rebuild — DuckDB VACUUM does not always return freed blocks
  to the file; the census is the metric, findata `store_sweep.py`
  doctrine). `make maint-check` runs the read-only health pass:
  `ingest-check` + `katha-check` + the block census (any red leg fails it).
- `make db-backup` — legacy lane into `db-backups/` (named manual
  backups live there: pre-bge-drop, pre-whiten).
