# Parva Ingest Procedure (parva_parse.md)

How to add the next Mahābhārata parva to the sanathanam system. Written
2026-12-06, after the Adi Parva pilot (see `PROJECT_MAP.md`, `ARCHITECTURE.md`).
For the next agent session: follow this file top to bottom.

> **Story rendering** (taking a shloka range → the detailed story-style
> discussion) has its own procedure: `doc/procedures/story_render.md`.

## 0. Preflight — gather the source PDF

- The source edition is the **bilingual Kumbhakonam (Southern) facing-page
  study edition**: even pages = Sanskrit (Devanāgarī), odd pages = English,
  verse-by-verse BORI CE collation in the apparatus.
- **Main source base**: https://itihasa.io/mahabharata (the AI-assisted
  study edition that generates these PDFs; colophon credits Gemini Neon /
  itihasa.io). This repo's inputs are the downloaded PDFs of that edition,
  one per parva.
- Place the PDF under:
  `/mnt/scratch/sync/Books/Sanskrit/MahaBharatha/<Name> Parva/*.pdf`
  (e.g. `Sabha Parva/Adhyayas_*.pdf`).
- Only Adi Parva exists today; the other 17 parvas must be obtained first.

## 1. Register the parva in `helpers/parva_io.py`

- Edit `PARVA_MAP`: uncomment the parva number, confirm the directory name
  and short DB name (e.g. `2: ("Sabha Parva", "sabha")`).
- Path conventions (implemented in `parva_io.py`):
  - dir: `<sanathanam>/<Name>_Parva/` (Adi is the historical exception at
    `Parvas/Adi_Parva/`)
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

## 3. Normalize verses → the UNIFIED store (single-DB era, 2026-12-08)

```bash
.venv/bin/python3 helpers/normalize_verses.py --parva 2          # run: --dry-run first
```

- `helpers/normalize_verses.py` replaces the legacy per-parva
  `Parvas/<X>_Parva/normalize_verses.py` (those are frozen; their DBs live
  in `Parvas/legacy/`). It parses the md `[P.A.V]` tags and REPLACES the
  parva's rows in `Parvas/database/shlokas.duckdb` (guard refuses the rewrite when
  the parva already has embedded rows unless `--force`), filling
  `english_folded` inline; `sanskrit` + `embedding` start NULL.
- Verify row count against the edition's claim:
  ```bash
  python3 helpers/sana_query.py --parva 2 --status
  ```

## 4. Attach Sanskrit from OCR

```bash
.venv/bin/python3 helpers/attach_sanskrit.py --parva 2           # unified store, NULL-only fill
```

- Builds a page→adhyāya seed map from the md (`ADHYĀYA N **p**` → even page
  `p-1`), parses `even_*.txt` slices, fills `sanskrit` where NULL.
- **Known gap:** verses whose OCR marker was lost (the DPI issue above). If
  rows remain missing after the 300-DPI pass, re-OCR those pages at 400 DPI
  (see `rerun_ocr_missing.py` pattern) and re-run attach — it only fills NULLs.

## 4.5 Repair OCR marker-loss duplication in the `sanskrit` column

Symptom: a verse row carries (a) a concatenated chunk spanning several ślokas
(several `॥ N ॥` markers in one cell), (b) the same chunk copied verbatim
across consecutive/nearby rows, or (c) a cell whose tail continues past its own
marker into the next verse. Root cause: the page→verse splitter lost a verse-end
marker and assigned the *rest of the page* to every subsequent row until the next
marker, i.e. one chunk becomes N identical rows.

Detection (run against `<parva>.duckdb`):

```sql
-- multi-marker cells (concatenation)
SELECT adhyaya, verse, sanskrit FROM verses
WHERE length(sanskrit) > 0 AND
      regexp_count(sanskrit, '॥\s*[०-९]{3}\s*॥') > 1;
-- exact duplicate chunks (same text sharing >1 row)
SELECT sanskrit, count(*) FROM verses
WHERE length(sanskrit) > 40 GROUP BY sanskrit HAVING count(*) > 1;
```

Repair, in order of preference:

1. **Self-contained split** — if a duplicate group's chunk has exactly one
   complete segment per member row, with the first segment's marker equal to the
   first verse and the last segment's marker equal to the last verse, split the
   chunk at `॥ N ॥` and assign segment *i* to verse *i* (2026-12-07: fixed 75
   rows this way, ch.2/3).
2. **OCR candidate restore** — for the rest, rebuild a per-chapter page window
   (`even_*.txt`, chapter start/end pages) of all marker→text candidates, then
   for each flagged row pick the first candidate for its verse number that
   differs from the current (corrupt) cell. Sanity-check against the row's
   `english` (e.g. v155 old "Rāma/Kṛṣṇa duo" vs English "dialogue of
   Dharmarāja with Kṛṣṇā" → candidate was right). 2026-12-07: 14 rows fixed
   this way (ch.2).
3. **Do NOT blindly overwrite** — genuine repeated formula verses exist (e.g.
   Parvasaṅgraha summary colophons repeat across parva entries); a candidate
   that equals the current text is *not* a fix. Only touch flagged rows.

Limitations (remaining as of 2026-12-07, ch.1–6): ~184 NULL/empty rows (lost
markers, re-OCR at 400 DPI), ch.3 has ~11 missing/14 dup-groups where the
needed verse appears on an **odd** page (OCR slices are even-pages only) — no
auto-fix until odd-page slices exist. Always record a repair run in the
Pipeline note of the affected render(s).

## 5. Embed

```bash
.venv/bin/python3 helpers/embed_alt.py --unified --parva 2 --port 8734 --column embedding
```

- ONE embed job at a time against :8734 (operator law) — new parvas queue
  behind whatever is running.
- Requires the serving leg: `helpers/llama_bge_servers.sh status` (bge-m3
  Q8_0 GGUF on :8734). If down: `make bge-server`.
- Embeds `english [SEP] sanskrit` (bilingual) in checkpointed batches of 32.
- Only NULL embedding rows are processed (resumable).
- The legacy per-parva `Parvas/<X>_Parva/embed_verses.py` is frozen.

## 6. Evaluate

```bash
python3 Parvas/Adi_Parva/eval_golden.py --parva 2 --golden <dir>/golden_queries.json
```

- **Golden queries are per-parva and must be hand-verified anchors** — the
  Adi set (14 queries) does not transfer. Write ~10–15 semantic queries with
  expected `(adhyaya, verse)` anchors by spot-checking the parva's text.
- MRR@10 target: Adi scored 0.536 (9/14 exact hits) on the served Q8_0.
  Investigate misses — most landed in the right adhyāya, so chapter-level
  recall is the sanity check.

## 7. Verify end-to-end

```bash
make sana-check      # per-parva via script flag → expect embedding_missing=0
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
