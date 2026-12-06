# Parva Ingest Procedure (parva_parse.md)

How to add the next Mahābhārata parva to the sanathanam system. Written
2026-12-06, after the Adi Parva pilot (see `PROJECT_MAP.md`, `ARCHITECTURE.md`).
For the next agent session: follow this file top to bottom.

## 0. Preflight — gather the source PDF

- The source edition is the **bilingual Kumbhakonam (Southern) facing-page
  study edition**: even pages = Sanskrit (Devanāgarī), odd pages = English,
  verse-by-verse BORI CE collation in the apparatus.
- Place the PDF under:
  `/mnt/scratch/sync/Books/Sanskrit/MahaBharatha/<Name> Parva/*.pdf`
  (e.g. `Sabha Parva/Adhyayas_*.pdf`).
- Only Adi Parva exists today; the other 17 parvas must be obtained first.

## 1. Register the parva in `helpers/parva_io.py`

- Edit `PARVA_MAP`: uncomment the parva number, confirm the directory name
  and short DB name (e.g. `2: ("Sabha Parva", "sabha")`).
- Path conventions (implemented in `parva_io.py`):
  - dir: `<sanathanam>/<Name>_Parva/` (Adi is the historical exception at
    `Adi_Parva/`)
  - DB: `<dir>/<short>.duckdb`
  - md: `<dir>/pdf_pipeline/*.md`
  - OCR: `<dir>/ocr_sanskrit/even_*.txt`

## 2. Convert the PDF to markdown (per-parva pipeline)

```bash
.venv/bin/python3 helpers/pdf/pdf_conv_md.py \
  "<pdf>" <dir>/pdf_pipeline --max-pages 5000
```

- `--max-pages` default is 200 — always raise it (Adi needed 5000 for 4523 pages).
- **Even (Sanskrit) pages will extract as U+FFFD garbage** with the local
  engine — the font mapping in the PDF is broken. Do NOT use the local text
  layer for Sanskrit. Use Indra OCR over even pages:
  ```bash
  .venv/bin/python3 helpers/pdf/pdf_conv_md.py <evenpage>.pdf <out> \
    --engine indra --no-images
  ```
- Full even-page OCR: `ocr_all_even.py` (batch, resumable 8-page chunks) →
  `ocr_sanskrit/even_*.txt`.

### OCR DPI — use 300 (targeted 400 for stragglers), NOT 200/500+

- `helpers/pdf/indra_engine.py` defaults to `DPI = 200.0` — **raise it**.
- **Finding (2026-12-06, conclusive):** Indra @200 DPI loses verse-end
  markers (`॥ ११४ ॥` etc.) on some pages — the glyphs are too small.
  Run A/B on pages 48/86/162:
  - 200 DPI: markers missing (e.g. page 86 jumps `२०९ → २५०`)
  - 300 DPI: markers recovered (`२१०` appears)
  - 400 DPI: same recovery; 500 DPI gets *worse* (loses markers again)
- **Standard: 300 DPI for the full even-page pass.** If 300 leaves
  unrecovered rows, do a targeted 400 DPI pass on only those pages (union the
  results; the attach is idempotent and fills only NULLs). Never go to 500+.
- Measured yield on Adi (401 missing rows): 300-DPI pass recovered ~175
  rows; targeted 400 recovered ~31 more; the residual ~195 rows are
  garbled-marker losses — accept as a documented gap (~98% coverage).

## 3. Normalize verses → duckdb

```bash
python3 Adi_Parva/normalize_verses.py --parva 2
```

- Reads the md, pulls `[2.A.V]`-style tags (parva number is now in the
  regex), writes `<sabha>.duckdb` with schema:
  `parva, adhyaya, verse, verse_end, english, bori_ce, sanskrit, page, embedding`.
- Verify row count against the edition's claim:
  ```bash
  python3 helpers/sana_query.py --parva 2 --status
  ```

## 4. Attach Sanskrit from OCR

```bash
python3 Adi_Parva/attach_sanskrit.py --parva 2
```

- Builds a page→adhyāya seed map from the md (`ADHYĀYA N **p**` → even page
  `p-1`), parses `even_*.txt` slices, fills `sanskrit` where NULL.
- **Known gap:** verses whose OCR marker was lost (the DPI issue above). If
  rows remain missing after the 300-DPI pass, re-OCR those pages at 400 DPI
  (see `rerun_ocr_missing.py` pattern) and re-run attach — it only fills NULLs.

## 5. Embed

```bash
python3 Adi_Parva/embed_verses.py --parva 2
```

- Requires the serving leg: `helpers/llama_bge_servers.sh status` (bge-m3
  Q8_0 GGUF on :8734). If down: `make bge-server`.
- Embeds `english [SEP] sanskrit` (bilingual) in 10K-row checkpoints.
- Only NULL embedding rows are processed (resumable).

## 6. Evaluate

```bash
python3 Adi_Parva/eval_golden.py --parva 2 --golden <dir>/golden_queries.json
```

- **Golden queries are per-parva and must be hand-verified anchors** — the
  Adi set (14 queries) does not transfer. Write ~10–15 semantic queries with
  expected `(adhyaya, verse)` anchors by spot-checking the parva's text.
- MRR@10 target: Adi scored 0.536 (9/14 exact hits) on the served Q8_0.
  Investigate misses — most landed in the right adhyāya, so chapter-level
  recall is the sanity check.

## 7. Verify end-to-end

```bash
make fresh-check   # (add --parva) → expect embedding_missing=0
make query Q="..." # semantic retrieval works on the new parva
make exact K=2.1.1
```

## 8. Known limitations / notes

- **duckdb single-writer** — never run embed/attach concurrently; read-only
  helpers print the holding PID when locked.
- **Numbering**: Kumbhakonam tags are canonical; BORI CE refs are stored in
  `bori_ce` and never mixed in a citation. The apparatus may resegment
  prose into different unit numbers — keep both.
- **Unnumbered prose/Vulgate-only units** (the `†` apparatus lines) may have
  no clean verse mark; they are the main source of missing-Sanskrit rows.
- **TeleOCR exists** (`helpers/pdf/teleocr_engine.py`, llama-server :8731)
  but is slower and has a parked dense-page repeat-loop risk — use only as a
  last resort for stubborn pages.

## 9. Story-render workflow (unchanged)

- The "story format" renders (1.3.x etc.) are generated per-user-request
  from the OCR/DB text, Devanāgarī-only, full-shloka blockquotes, native
  terms, `[BORI CE …]` cross-links. See PROJECT_MAP.md §5 for the format
  conventions.
