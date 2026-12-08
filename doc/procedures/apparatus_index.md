# Apparatus index (editorial prose leg)

The verse stores (`shlokas`, `shloka_chunks`) carry only translated verse
text. Around the verses the printed source carries **editorial apparatus**:
chapter titles + introductions, per-spread plot summaries
(`1.8.4–6 (Title): prose…`), and critical-edition commentary notes. These
answer story-unit queries ("which upaparva has the Sukanyā tale?",
"cross-reference for the snake-speech") that no verse-derived table can
carry. This procedure owns that corpus: parse → apply → embed → serve.

## Store shape

Table `apparatus` in `Parvas/katha.duckdb` (NOT a new DB — katha_fresh
rebuilds only `sections`, so apparatus survives story rebuilds):

```
parva INT, kind TEXT,          -- chapter | spread | commentary
adhyaya INT, verse_lo INT, verse_hi INT,
upaparva TEXT, title TEXT, text TEXT,
embedding_granite FLOAT[384]   -- granite-embedding-97M-r2 via :8733
```

Granite is the ONLY apparatus model (operator ruling 2026-12-08): apparatus
rows are long editorial prose where bge-m3's 1024-d model ran at
~0.2–0.4 rows/s on this 4-core box. The legacy bge `embedding FLOAT[1024]`
column was dropped on 2026-12-08 (backup:
`Parvas/db-backup/katha_backup.pre-bge-drop.db`). Verse/katha/doc legs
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
default on; `--no-apparatus` to drop). `sana_query.py` shows a top-3
"apparatus context" block under verse hits (`--no-apparatus` disables).
The leg skips with a note when katha.duckdb is writer-locked — never
blocks verse serving.

## Known gaps

- Sabhā has no `sabha_parva_pdftotext.txt` raw (its verses came from md
  spreads) — export or md-parse before a Sabhā apparatus pass.
- Folding is English-only (`fold()` NFD-strip destroys Devanagari
  matras); `sanskrit` stays exact-match in the lexical leg.

## Backup

`helpers/backup_stores.py --keep 3 --verify` covers katha.duckdb (hence
apparatus) alongside shlokas + doc_index; Makefile: `make db-backup`.
