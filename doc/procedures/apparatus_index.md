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
embedding FLOAT[1024]          -- bge-m3 Q8_0 via :8734
```

Parsed from `Parvas/<X>_Parva/<x>_parva_pdftotext.txt` by
`helpers/apparatus_fresh.py`. Adi baseline: 260 chapter rows + 2,000
spread summaries + 4,525 commentary rows = 6,785; upaparva banner
detection from `PARVA I: … — ADHYĀYA N` headers (19 upaparvas).

## Runbook

```bash
Q=".venv/bin/python3 helpers"
$Q/apparatus_fresh.py --check          # counts + samples, NO writes
$Q/apparatus_fresh.py --apply          # upsert rows (embeddings carried by natural key)
$Q/apparatus_fresh.py --embed --port 8734   # NULL-only, resumable
```

- **`--check` before `--apply`, always** — layout drift in a new parva's
  pdftotext changes the line grammar; check prints orphan-line count +
  samples so drift is visible before rows land.
- **Embedding is the only server work** — length-aware packing is
  mandatory: apparatus texts are paragraphs (Adi median 422 chars, p90
  1,614, max 3,114 — ~3× verse cost). `--embed` packs ≤32 rows AND
  ≤16,000 chars per POST, timeout 300 s. One embed job at a time
  (see memory law); verse embeds queue behind it.
- **Re-apply safety**: `--apply` on an applied parva re-inserts rows and
  carries existing embeddings by natural key — no accidental NULL-out.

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
