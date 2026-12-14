# Adi Parva Pilot — Verse Index & Retrieval

Status: pilot build (2026-12-06). Architecture per PROJECT_MAP.md §3–4.

## Files
| file | purpose |
|---|---|
| `normalize_verses.py` | `pdf_pipeline/Adhyayas_1_260.md` → verse rows in `adi.duckdb` (10,961 rows; Kumbhakonam + BORI CE tags + English) |
| `attach_sanskrit.py` | Indra OCR slices (`ocr_sanskrit/even_*.txt`, `indra_170_178.txt`) → Devanāgarī text joined on (adhyāya, verse) |
| `embed_verses.py` | bge-m3 Q8_0 (served, :8734) embeddings → `verses.embedding FLOAT[]` |
| `verse_query.py` | semantic retrieval via duckdb `list_cosine_similarity` |
| `verse_fetch.py` | typed-key exact lookup: `1.174.4` → row (no fuzzy) |
| `eval_golden.py` | golden retrieval test (`golden_queries.json`, 14 queries) → MRR@10 |
| `golden_queries.json` | 14 semantic queries with expected verse anchors |
| `ocr_all_even.py` | batch Indra OCR of all even (Sanskrit) PDF pages (resumable chunks) |

## Schema (`adi.duckdb`, table `verses`)
```
adhyaya INT, verse INT, verse_end INT, english TEXT,
bori_ce TEXT, sanskrit TEXT, page INT, embedding FLOAT[]
```

## Run order (full rebuild)
```
python3 normalize_verses.py      # English rows
python3 ocr_all_even.py          # Sanskrit OCR (background, long)
python3 attach_sanskrit.py       # join Sanskrit
python3 embed_verses.py          # embeddings (served bge-m3 Q8_0 :8734)
python3 eval_golden.py           # retrieval metrics
python3 verse_query.py "query"   # live semantic search
python3 verse_fetch.py 1.174.4   # exact key lookup
```

## Notes
- duckdb is single-writer: never run two scripts on `adi.duckdb` at once (embed holds the lock).
- `page` column maps English spread to PDF page; Sanskrit pages are even and one ahead.
- Embedding backend: `helpers/llama_servers.sh` (generic leg manager) serves
  `../models/bge-m3-q8_0.gguf` (Q8_0, 1024-d) on :8734 (`make bge-server`;
  the A/B granite-embedding-97m-r2 leg is :8735, `make granite-server`) — required for embed/query/eval. ONNX fallback was removed (2026-12-06).
- The canonical front door is `helpers/sana_query.py` and `helpers/sana_fresh.py` (see `Makefile`).

## Status (2026-12-14): superseded by the unified store

The pilot pipeline above is historical. The canonical tools now live in
`helpers/` (parva-aware, unified store `Parvas/database/shlokas.duckdb`):

- `normalize_verses.py` / `attach_sanskrit.py` / `ocr_all_even.py` — the
  per-parva pilot copies moved to `bench_data/adi_pilot/` (gitignored
  durable scratch); the helpers versions own the unified pipeline.
- `verse_fetch.py` / `verse_query.py` — parked in `bench_data/adi_pilot/`; use `helpers/sana_query.py`
  (`--exact` for typed-key lookup) and `make query` / `make exact`.
- `embed_verses.py` / `eval_golden.py` — moved to `helpers/` (still live;
  `make eval` now calls `helpers/eval_golden.py`). `golden_queries.json`
  stays per-parva (eval reads `<parva_dir>/golden_queries.json`).

The pilot `adi.duckdb` remains as an immutable snapshot; the unified store
is authoritative for all parvas.
