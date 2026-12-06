# sanathanam — Pilot Architecture & Implementation Record

Status: working architecture, 2026-12-06. Records how the Ādiparva pilot is
built (storage, embedding, serving, querying, refresh) so future sessions and
the >50K-śloka scale-out (PROJECT_MAP.md §4) have one source of truth.

Companion docs: `PROJECT_MAP.md` (sources, numbering/naming model, PDF
pipeline, scaling plan, worked example).

---

## 1. Components

| Component | Path | Role |
|---|---|---|
| verses database | `Adi_Parva/adi.duckdb` | single corpus store (duckdb, single-writer) |
| normalize | `Adi_Parva/normalize_verses.py` | md → `verses` table (10,961 rows) |
| sanskrit attach | `Adi_Parva/attach_sanskrit.py` | OCR slices → `verses.sanskritkrit` |
| embed | `Adi_Parva/embed_verses.py` | bge-m3 vecs → `verses.embedding` (backend switch) |
| exact fetch | `Adi_Parva/verse_fetch.py` | typed-key exact lookup (pilot-era) |
| semantic query | `Adi_Parva/verse_query.py` | cosine top-k (pilot-era) |
| golden eval | `Adi_Parva/eval_golden.py` | MRR@10 over 14 golden queries |
| server manager | `helpers/llama_bge_servers.sh` | start/stop/restart/status for :8734 leg |
| query front door | `helpers/sana_query.py` | unified exact+semantic+status CLI |
| refresh | `helpers/sana_fresh.py` | check/apply drift (search-fresh equivalent) |
| glue | `Makefile` | targets for all of the above |
| bge-m3 Q8_0 model | `models/bge-m3-q8_0.gguf` | 634.6 MB, 1024-d, served on :8734 |
| ocr slices | `Adi_Parva/ocr_sanskrit/even_*.txt` | full 2,260 even-page Indra OCR output |

## 2. Storage schema (`verses`, adi.duckdb)

| column | type | source |
|---|---|---|
| `adhyaya` | INT | normalize (from md) |
| `verse` | INT | normalize (Kumbhakonam numbering) |
| `verse_end` | INT | normalize (range end, = verse when single) |
| `english` | TEXT | normalize (odd pages) |
| `sanskritkrit` | TEXT | attach_sanskrit (even-page OCR: `॥ २४१ ॥` Devanāgarī digits) |
| `bori_ce` | TEXT | normalize (apparatus `[BORI CE 1.X.Y]`) |
| `embedding` | FLOAT[] | embed_verses (1024 dims; list type, not array) |

Numbering doctrine (from PROJECT_MAP.md §2): Kumbhakonam tags are canonical;
BORI CE numbers stored alongside, never mixed in one citation.

## 3. Embedding backend (the 2026-12-06 pivot)

The pilot originally used **local ONNX FP32** (bge-m3, `model.onnx` +
`tokenizer.json`). On 2026-12-06 the user switched to a **quantized,
llama-server-served** leg — the ONNX model was validated, then **deleted**
(2026-12-06): the served Q8_0 is the only backend now.

- Model: `bge-m3-q8_0.gguf` (ggml-org official Q8_0 conversion; sha256
  `aa473d51f451a22f0fcf39ba3330c14bed38a385712b1113440f69df4047a173`).
- Q4_0 variant was fetched and smoke-tested but **dropped per user decision**
  ("Q8 is good enuf. no need of A4", m00900). Fidelity vs Q8: Q8↔Q4
  cosine ≈ 0.972–0.978; Q8↔FP32 ONNX cosine ≈ 0.75–0.81 (pooling mismatch,
  see §4).
- Leg: port **8734**, `--embeddings --pooling mean`, `-c 16384 -b 16384
  -ub 16384 -np 2 -t 3`, jemalloc env, `setsid` detached, log
  `logs/bge-m3-server.log`.
- HTTP API: `/v1/embeddings` (OpenAI-compatible, batched) — used by all
  clients; `/embedding` (single) still works.
- Measurement (bench `bench_embed_backends.py`, 2026-12-06):
  - ONNX FP32: 155.5 ms/embed (batch 64, CPU). DELETED (2.2 GB).
  - HTTP Q8_0 :8734: **71.8 ms/embed** (batch 256) — ≈2.2× faster.
  - Q8_0 model file 634.6 MB; server RSS ≈ 290 MB class.

## 4. Pooling note (why Q8 vs FP32 cosine is ~0.76)

ONNX `sentence_embedding` output uses the model's built-in (CLS-style)
pooling; the llama-server leg uses `--pooling mean`. Vectors from the two
backends therefore live in slightly different spaces (cosine ≈ 0.76), which
is expected and harmless **as long as one backend is used consistently for
both indexing and querying**. Golden eval (§7) is run against the served
backend to validate retrieval quality in that space.

## 5. Query path

- `sana_query.py --exact 1.174.4` → `KEY_RE` `^(?:1\.)?(\d+)\.(\d+)$`,
  exact row, exit 1 if `not in store` (never fuzzy falls-through).
- `sana_query.py "<text>"` → embed via :8734 → duckdb
  `list_cosine_similarity(CAST(embedding AS FLOAT[]), ?)` ORDER BY sim DESC
  LIMIT k (default 8).
- `sana_query.py --status` → corpus counts (total/embedded/sanskrit/bori).

## 6. Concurrency & refresh design

- duckdb is **single-writer**: a writer transaction blocks even read-only
  attach. Helpers open `read_only=True` and catch `duckdb.IOException`, then
  print the holding PID (witr-style diagnostic).
- `embed_verses.py` checkpoints **every 512 rows** (commit between batches)
  so readers get query windows during a long embed. (The 2026-12-06
  background run predates this patch; later runs benefit.)
- `sana_fresh.py` mirrors `search-fresh`:
  - `--check`: drift report, exit 0 fresh / 1 stale.
  - `--apply`: attach_sanskrit then embed missing rows (idempotent,
    NULL-only), refuses while a writer lock is held.

## 7. Status (2026-12-06 evening)

- Full corpus embedded via :8734 Q8_0: **10,961/10,961 vectors**.
  Sanskrit attached: **10,560/10,961** (401 rows missing — OCR verse-mark
  loss, see §9).
- `eval_golden.py` against served Q8_0: **MRR@10 = 0.536, 9/14 exact-verse
  hits**; all misses save one land in the right adhyāya. (First run showed
  0.000 — an eval bug comparing `(parva, adhyaya)` against `(adhyaya,
  verse)`; fixed to drop the leading parva element.)
- ONNX FP32 model deleted; scripts are http-only. Server leg :8734
  confirmed UP / 1024-d / healthy.

## 8. Decisions log

- Q4_0 dropped — Q8_0 sufficient (user, m00900).
- Served llama-server chosen over local ONNX for speed/memory (user,
  m00826); ONNX deleted after validation (user, m01050).
- Helpers live in `helpers/` + `Makefile` — sanathanam is independent of the
  findata-graph repo (user, m00932): do NOT depend on findata Makefiles.
- Query/refresh helpers use read-only connections + lock diagnostics.
- Embed script remains resumable: only NULL `embedding` rows are processed.
- Embed transactions checkpoint per 10K rows (duckdb autocommits each
  `executemany`; explicit COMMIT errors, so none is issued).

## 9. Known data-quality gap — 401 rows missing Sanskrit

`attach_sanskrit.py` matched 10,560/10,961 rows. The 401 missing rows span
200 adhyāyas (worst: ch. 2 ×17, ch. 3 ×16, ch. 107 ×11, ch. 68 ×10).
Root cause: **OCR verse-mark loss** — the OCR slice text is missing the
`॥ n ॥` marker or has it garbled (e.g. page 48 marks `[115, 152, 113,
154]`; page 86 jumps `206…209 → 250`), so the attach can't locate those
verses. The Sanskrit text itself exists in the OCR; only the marker was
lost. Fix options: repair markers via adjacent-verse interpolation or a
second Indra OCR pass over the affected pages (mostly early chapters 1–3
and scattered later ones); or fuzzy-match OCR lines against the English
translation to attach by content.
