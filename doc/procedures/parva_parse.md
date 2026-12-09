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

## 4.6 Repair glyph/pattern-tier OCR errors in the `sanskrit` column

§4.5 covers structural damage (concatenated/duplicated chunks). A
second, systematic tier sits *inside* otherwise well-formed cells —
Indra OCR glyph errors that survive the marker machinery:

- stray `|` and standalone ASCII `1` / `॥I` (daṇḍa misreads at line
  starts), `। ।` double-daṇḍa artifacts, leading orphan `।`;
- line-break hyphenation (`पार्था- न्समागतान्`);
- systematic glyph misreads: `बुद्द्ध` for बुद्धि, `श्रद्दधा` for
  श्रद्धा, `द्ध्रा` for द्धा.

**Census first** (2026-12-09, all ingested parvas): per-parva counts
of NULL/empty cells, ASCII artifacts, `|`, `। ।`, hyphenation,
multi-marker cells, duplicate chunks, and the watchlist clusters.
The 2026-12-09 census found the §4.5 structural damage had
*re-entered* the unified store (19,320/27,555 multi-marker rows):
the 2026-12-07 repairs landed on the legacy per-parva DBs, and the
2026-12-08 unified re-ingest (normalize → attach from raw OCR
slices) rebuilt the chunks. Lesson: **repairs must land in the
unified store, and census after every re-ingest.**

**Repair: `helpers/fix_sanskrit.py`** (backup to
`Parvas/db-backup/shlokas_backup.pre-sanskrit-fix.db` first; `--dry-run`
reports, `--apply` writes in one transaction):

1. **Clean split** — identical chunk across a consecutive
   same-adhyāya span exactly covered by its markers: split at markers
   (2026-12-09: 14,962 rows).
2. **Segment consensus** — per (adhyāya, verse) segment map from all
   remaining cells; assign where every copy agrees (5,133 rows).
   Conflicting segments (483 rows) and missing segments (575) are
   reported for §4.5 method-2/manual handling — never guessed.
3. **Pattern tier** — the unambiguous artifact rules above (2,228
   rows newly touched).
4. **Reading tier** — explicit witnessed fixes only (story-render
   gloss or apparatus note as witness), guarded on the expected
   substring being present (5 applied at first run). Two entry forms:
   `old=None` fills only an empty cell; `old=<text>` replaces that
   substring. The guard is checked against the cell as the earlier
   phases left it **and against the original cell**, so a whole-cell
   reading (`old` = the entire current blob) outranks whatever the
   clean-split/consensus/pattern tiers proposed.

### Residue review — the misread-marker disease (2026-12-09)

After the first run 110 rows stayed pending (90 segment-consensus, 16
pattern-tier proposals) and were reviewed one by one against the row's
`english` before applying (67 applied via `--keys-file`, the reviewed
accepts). The 39 rejected proposals exposed the mechanism behind every
remaining multi-marker cell:

- A blob is a run of **consecutive verses** whose chunk landed in two
  rows: the row named by its last marker (correct) and the row named by
  a **misread marker**. The misread is always a digit swap
  **१ ↔ ५** (`१२`→`५२`, `१३`→`५३`, `१९`→`५९`, `१०१`→`१०५`,
  `४१`→`४५`, `१११`→`१५५`), which is why it survives the text-layer
  agreement gate (one digit off, rest identical).
- A segment-consensus "own split" of such a blob **launders the wrong
  verse into a well-formed cell**: the row keeps the segment whose
  marker equals its own number, but that marker is the misread one.
  The cell then passes every census metric while holding another
  verse. **Never accept a split without the `english` witness.**
- Recovery (37→0 multi-marker cells): enumerate renumberings where
  the true numbers are consecutive and each differs from the read
  marker only by ५→१ (`/mnt/data/tmp` scratch generator, 37 blobs,
  every one unique). In 34 blobs the true rows already held the right
  text — the blob was a stray copy and its own row was an *orphan*
  holding no text of its own. Three segments filled NULL rows
  (1.191.16, 1.219.31, 3.81.111). The 38 orphans were transcribed from
  the page image (Sanskrit pages are the even 1-based pages, 5 verses
  per page; band-render the lines between markers at 340 dpi) and
  written as whole-cell reading entries.

Lessons:

- **`english` is the identity witness**; a marker equal to the row
  number is not. Accept a proposal only when the carved Sanskrit says
  what the row's translation says.
- **Half markers**: a verse-end whose closing `॥` was lost
  (`… मोदते ॥ १८` + next verse) is invisible to the marker regex and
  lets the next verse spill into the cell. Search for orphan `॥ अंक`
  without a closing `॥`.
- **LaTeX apparatus tags** (`$$[ B O R I … ]$$`) must be stripped by a
  LaTeX-aware rule placed *before* the digit rules; the generic rule
  shreds them into digits. The apparatus table
  (`Parvas/database/katha.duckdb`, `apparatus`) already carries the
  BORI mapping, so stripping loses nothing.
- **The PDF text layer is a locator, not a source.** Its markers are
  reliable for finding the page; its letters are font-mangled in ways
  that do not form a substitution cipher (cluster garbles such as
  `र्द`→`दर्श`, plus Arabic/Cyrillic/PUA codepoints). The `apparatus`
  `spread` rows are English summaries, not Sanskrit. Read the image.
- **Scan all multi-marker cells, not only the proposed ones** — the
  conflicts phase B could not resolve (two candidates) had the same
  structure and fell to the same renumbering.
- **Some cells carry a markdown heading** (`## वैशंपायन उवाच।` inside
  `sanskrit`, e.g. 1.143.1, 3.308.1). Harmless to the census; strip at
  render or in a later hygiene pass.
- **Out of scope, still open**: text-level OCR noise inside
  well-formed cells (`जम्मुरुग्रं`, `दष्ट्या`, `रख्नैः`), present
  identically in the stray copies — a separate pass. About six of the
  38 transcriptions have one uncertain cluster each (3.269.15,
  3.290.15, 3.308.5, 3.81.155, 1.214.15, 1.157.5); they are far better
  than the wrong blob but deserve a second look at 500 dpi.
- 3.97.11–15 was a second shape of the same disease, an **off-by-one
  inside well-formed cells**: v11 was NULL and its verse sat at the head
  of row 15's cell; row 12 kept only its second half; row 15's own verse
  (`एते च नातिधनिनो…`) was absent. The `english` flagged it (row 15
  translated a request for wealth, the cell held "a wind arose"); the
  page (Vana p.1730) settled all three. Nothing was multi-marker, so
  the four gated metrics were green throughout.
- **The `english` cell often quotes the Sanskrit** (italic `_gloss_`,
  usually IAST). Transliterating the cell to IAST and testing whether
  the quoted glosses occur turns the witness into a machine check.
  Probe 2026-12-09 (consonant skeleton, anusvāra/visarga normalised):
  Vana 12,158 rows → 6,747 hit, 892 near (sandhi/hyphen), 1,337
  mismatch (11%), 2,160 without a usable gloss; Adi 137 mismatches
  (1.3%; 75% of rows carry no gloss); Sabha 182 (4.2%; 91% carry no
  gloss). A sampled page of the Vana mismatches was almost all glyph
  OCR errors where the gloss carries the right reading
  (`संशितन्रतम्`/saṃśitavratam, `श्रभृतां`/śastra-bhṛtāṃ,
  `पद्िनी`/padminī), plus a few true EN↔SK shifts (3.80.127,
  3.153.11). Coverage is limited by the translation, not the method:
  it is a full check for Vana, partial for Adi, near-blind for Sabha.
  Probe script: `/mnt/data/tmp/opencode/gloss_probe.py` (scratch).
- Never pipe an `--apply` run through `head`/`grep`: the closed pipe
  kills python mid-transaction. Redirect to a file.

Changed rows get `embedding=NULL` (vectors are bilingual
`english [SEP] sanskrit`, §5) — **run this repair BEFORE the §5 embed
of a new parva**, and re-embed changed rows after a repair run.
Record every run in the affected renders' Pipeline notes (§4.5).
Post-repair census 2026-12-09: pipe 7,845→0, double-daṇḍa
5,664→0, multi-marker 19,320→373 (conflict residue), dup groups
5,728→63, watchlist 548→13. After the residue review and recovery
(same day): multi-marker 19,320→**0** in all three parvas, NULL cells
107→104, baseline re-adopted (`doc/ingest_baseline.json`).

## 4.7 Guard rails against silent ingest damage

Every glitch below occurred on real runs; each guard exists because the
failure was silent, not loud.

### The numbering authority: the PDF text layer

The Sanskrit PDF carries a text layer whose **letters** are font-mangled
(`हाभारतेवनपवर्` for `महाभारते वनपर्वणि`) but whose **verse-end numbers are
printed correctly** (`॥ १५ ॥`). Indra OCR does the opposite: letters are
right, digits are wrong (`१५` → `५५`, `११` → `५१`), and several verses are
flattened onto one line.

Consequence: **never key a Sanskrit segment by its OCR-read number.**
`258 of 260` Adi, `103 of 103` Sabha and `309 of 315` Vana adhyayas carry
the exact printed sequence `1..N` in the text layer — that sequence, not
the OCR digits, is the identity of a verse.

`helpers/attach_sanskrit_tl.py` implements it: per page, zip the OCR
segments (split at every `॥ … ॥`) with the text-layer numbers for the same
page, and accept the zip only when both counts are equal and the two
number sequences agree at ≥50% of positions (a shifted zip collapses that
agreement, so a page with a missed or spurious marker is skipped instead of
shifting its neighbours). Scope is defective rows only — `sanskrit` NULL,
a cell with more than two `॥` pairs (flattened blob), or a cell with no
marker at all. Healthy rows are never rewritten; `--dump plan.json` writes
the plan for review.

| failure it prevents | guard |
|---|---|
| Chapter-window collapse: `build_page_map` maps EVERY seeded page, so inverting it (`{a: pg for pg, a in ...}`) keeps the LAST page of a chapter and OCR targets shrink to slivers | `attach_sanskrit.chapter_seeds(page_map)` — first page per adhyaya, monotonic-validated (raises on a broken seed map). This is the only sanctioned window source for OCR targeting, bracket windows and coverage checks. |
| Attach "processed N lines" while most lines matched nothing | attach census prints `marker_lines / filled / already / no_row / dropped_no_adhyaya` + remaining NULLs; `--strict` exits 1 on dropped lines, >5% unmatched markers, or markers that matched nothing. |
| Marker dropped because a slice chunk starts before any chapter seed | `pages_no_context` in the census (`parse_slice(diag=...)`) |
| Verse lost or duplicated because its printed number was mis-OCR'd (`१५`→`५५`), or two verses flattened onto one line | `helpers/attach_sanskrit_tl.py` — sequence identity from the text layer, page-level count+agreement gate |
| Rows written without their own marker (a fragment by construction) | `with_marker()` appends `॥ N ॥`; `ingest_check.fragment` fails the gate if it regresses |
| NULL rows with no provenance (OCR lost the marker vs attach bug vs never OCR'd) | `helpers/ingest_check.py` classifies each NULL: `marker_lost` (marker in no bracketing OCR page), `marker_present` (marker IS there → attach/parse bug), `no_bracket` |
| Structural damage re-entering the store after re-ingest (multi-marker chunks, dup groups, fragments) | `ingest_check` metrics `multi_marker / dup_groups / fragment` compared to a baseline |
| A verse sitting in the wrong row under a well-formed cell (misread १↔५ marker; every census metric green) | No automated guard yet — the witness is the row's `english`. `fix_sanskrit` proposals are applied through `--keys-file` (reviewed accepts only), never wholesale; a split that cannot be checked against `english` stays pending |
| OCR glyph error inside a well-formed cell, or an EN↔SK shift (`गोपुच्छक्षेषु`/gopuccharkṣeṣu, `पद्िनी`/padminī) | **Gloss witness, report-only**: the `english` cell usually quotes the Sanskrit phrase (`_gloss_`, IAST); `ingest_check` transliterates the cell and reports `gloss hit/near/mismatch/no_english` per parva, and `--gloss-review DIR` writes per-parva mismatch lists to `Parvas/database/gloss_review/`. `render_extract` runs the same check per rendered verse and **fails the render** on `gloss_mismatch` (like the other gaps; `--allow-gaps '<reason>'` overrides). Coverage is bounded by the translation: near-full for Vana, partial for Adi, near-blind for Sabha |
| A reading-tier fix silently skipped because an earlier phase had already rewritten the cell | Phase D matches `old` against the original cell too and overrides the earlier proposal |
| Regressions going unnoticed | `make ingest-check` (`ingest_check.py --check`) exits 1 when any gated metric is worse than `doc/ingest_baseline.json` (tracked, unlike the store); `--update-baseline` after a deliberate repair |
| Story renders built from a regressed store — the gap becomes a quiet line in a Pipeline note | `helpers/render_extract.py` runs the census preflight (same `ingest_check.store_counts` + `regressed`) before extracting anything: `--no-preflight` skips it, and a regressed parva exits 1 |
| `missing_en` / `missing_sk` / `mismatch_vs_store` printed but never failing (the exit code was 0 by construction) | same tool exits 1 on gaps; `--allow-gaps '<reason>'` exits 0 and the reason belongs in the Pipeline note. The store `english` cell carries the `**[1.1.1]**` key prefix the md spread does not — `_store_body()` strips it, else every verse is a false mismatch |
| A stale katha index or a regressed store hiding behind "green" tooling | `make maint-check` = `ingest-check` + `katha-check` + `db_maint.py --check`: one read-only health command, any leg red fails it |

Workflow: after any attach/repair `--apply`:

```bash
.venv/bin/python3 helpers/attach_sanskrit_tl.py --parva N            # dry run + census
.venv/bin/python3 helpers/attach_sanskrit_tl.py --parva N --apply    # backup-guarded
.venv/bin/python3 helpers/embed_alt.py --unified --parva 0 --port 8734 --column embedding
make ingest-check            # census gate (baseline diff) + gloss report line
.venv/bin/python3 helpers/ingest_check.py --gloss-review   # refresh the per-parva
                              # gloss mismatch lists (Parvas/database/gloss_review/)
make maint-check             # read-only health: ingest gate + katha drift + block census
.venv/bin/python3 helpers/attach_sanskrit.py --parva N --strict
```

The gate that protects the *output* is the render-side preflight, because a
regressed store is only harmful once it becomes markdown:

```bash
make preflight PARVA=N       # cheap census (no OCR scan), PARVA=0 = all parvas
.venv/bin/python3 helpers/render_extract.py --parva N --preflight-only
.venv/bin/python3 helpers/render_extract.py --parva N --adhyaya A --lo L --hi H
                             # preflight, then fail on missing_en/missing_sk/mismatch
```

`make katha-fresh` depends on `preflight`, so the story index cannot be rebuilt
from a regressed store. The deep census (`marker_lost` classification, OCR page
scan) stays in `make ingest-check` — the preflight is the fast four-metric gate.

If the census shows `marker_present` rows, the OCR has the text and the
attach/parse path is at fault — fix the matcher, do not re-OCR. If
`marker_lost` dominates, the marker is not on any bracketing page: re-OCR
exactly those windows at 400 DPI (never 500+), or leave the row NULL —
a wrong attribution is worse than a gap.

Recovery applies must (a) refuse without a store backup, (b) print a plan
census by class (NULL-fill / fragment / blob-replace / conflicts), and
(c) null the `embedding` of every changed row so the vector leg cannot
serve a stale vector. After applying, re-embed, then
`ingest-check --update-baseline`.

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
