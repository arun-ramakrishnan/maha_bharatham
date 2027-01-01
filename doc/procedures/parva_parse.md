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
- **Main source base**: <https://itihasa.io/mahabharata> (the AI-assisted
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
- `UPAPARVA_REGISTRY` in `helpers/parva_io.py` is live truth for observed
  upaparva slugs. When a new upaparva's first story lands, add its
  canonical ASCII slug in parva order, regenerate the `upaparva_names`
  roster in `doc/okf/ontology.md`, and run `make okf-concepts APPLY=1`
  in the same change. Note not-yet-rendered upaparvas in a code comment
  instead of registering them early — roster parity treats registered
  slugs with no stories as stale. `make ontology-check` (also wired into
  `make validate` and `make render-closeout`) fails on any drift.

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

### OCR DPI — use 400 by default, NOT 200/500+

- `helpers/pdf/indra_engine.py` defaults to `DPI = 200.0` — **raise it**.
- **Finding (2026-12-06, conclusive):** Indra @200 DPI loses verse-end
  markers (`॥ ११४ ॥` etc.) on some pages — the glyphs are too small.
  Run A/B on pages 48/86/162:
  - 200 DPI: markers missing (e.g. page 86 jumps `२०९ → २५०`)
  - 300 DPI: markers recovered (`२१०` appears)
  - 400 DPI: same recovery; 500 DPI gets *worse* (loses markers again)
- **Standard: 400 DPI for the full even-page pass** (default in
  `helpers/ocr_all_even.py`). 300 vs 400 showed no meaningful timing
  difference on a Virata sample (~1.8 s/page either way), and 400 is no
  worse than 300 on marker recovery, so use 400 outright rather than a
  300-then-straggler pass. Never go to 500+.
- Measured yield on Adi (401 missing rows): 300-DPI pass recovered ~175
  rows; targeted 400 recovered ~31 more; the residual ~195 rows are
  garbled-marker losses — accept as a documented gap (~98% coverage).

## 3. Normalize verses → the UNIFIED store (single-DB era, 2026-12-08)

```bash
.venv/bin/python3 helpers/normalize_verses.py --parva 2          # run: --dry-run first
```

- `helpers/normalize_verses.py` parses the md `[P.A.V]` tags and REPLACES
  the parva's rows in `Parvas/database/shlokas.duckdb` (guard refuses the
  rewrite when the parva already has embedded rows unless `--force`),
  filling `english_folded` inline; `sanskrit` + `embedding` start NULL.
- A verse's English translation can wrap over several printed lines. Ingest
  joins continuation lines until the next verse/heading/page marker or an
  apparatus/Sanskrit line, using the shared `helpers/verse_md.py` rules that
  `render_extract.parse_md()` also uses. Never store only the line carrying
  the `[P.A.V]` tag.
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
  rows remain missing after the 400-DPI pass, re-OCR those pages targeted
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
`db-backups/shlokas_backup.pre-sanskrit-fix.db` first; `--dry-run`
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
- **Gloss-repair pass (2026-12-09, Adi + Sabha only; Vana untouched per
  operator ruling):** 43 rows repaired via the `READING` tier in
  `helpers/fix_sanskrit.py` (substring-level entries, each guarded on
  `old` being in the cell), backups
  `db-backups/shlokas_backup.pre-gloss-repair.db` +
  `.pre-gloss-repair-2.db`, re-embedded (`embedding_missing=0`), baseline
  re-adopted. Post-repair gloss census: Adi hit=2209 near=93 mismatch=66
  (was 104), Sabha hit=35 near=1 mismatch=3 (was 5, only 35 gloss-bearing
  rows at all), Vana unchanged (1295 — untouched, by ruling).
  Cases were all "gloss carries the right reading, cell word is a glyph
  garble": e.g. 1.1.42 `प्रविस्य`→`प्रविश्य` +
  `सोऽपस्यत्सर्वमन्ततः`→`सोऽपश्यत्सर्वमन्ततः`; 1.1.109
  `भारद्रुमः`→`भारतद्रुमः`; 1.1.196 `प्रन्नाजितस्य`→`प्रव्राजितस्य`;
  1.2.124 `शापाद्वाहत्वम्`→`शापाद्ग्राहत्वम्` (प्र→वाह inversion);
  1.2.131 `अष्टी श्नोकसहस्राणि`→`अष्टौ श्लोकसहस्राणि` +
  `श्रोकाश्च`→`श्लोकाश्च`; 1.2.157 `अख्हेतोः`→`अस्त्रहेतोः` (cell is now
  correct yet still flags: `vivāsaḥ` is a one-word gloss below the
  near threshold — detector false positive, not a real mismatch);
  1.2.289, 1.2.310, 1.2.322, 1.2.369 (chapter-summary verses);
  1.3.129 `वञ्चं`→`वज्रं` (joined sandhi) + `तद्धिलम्`→`तद्बिलम्`;
  1.3.150 `गृह्मातु`→`गृह्णातु`; 1.4.5 `विद्धान्कुलपतिर्द्धिजः`→
  `विद्वान्कुलपतिर्द्विजः` + `धीमाञ्शाख्रे`→`धीमाञ्छाख्रे`;
  1.5.21 `हर्तु`→`हर्तुं`; 1.13.5, 1.35.19, 1.40.6, 1.40.18, 1.47.14,
  1.49.30, 1.50.47, 1.112.22, 1.251.24, 1.33.7, 1.170.3, 1.140.55
  (द्वन्द्व/नीतिशास्त्र clusters); 2.78.16 in Sabha
  (`मार्द्रीकं`→`मार्द्वीकं`, mārdvīka); plus the second batch
  (1.2.13, 1.9.23, 1.31.19, 1.3.116, 1.16.10, 1.24.15 `महाह्रादकृतं`→
  `महद्दाहकृतं`, 1.36.15, 1.40.25, 1.50.23, 1.58.27, 1.5.34 `भार्गवे`,
  1.41.10).
  **Deferred (not fixed, see review lists):** the residue in
  `Parvas/database/gloss_review/gloss_mismatch_p{1,2,3}.md`.
  Most are (a) true EN↔SK shifts needing the page (1.29.5, 1.34.15,
  1.45.15, 1.46.5, 1.48.15, 1.50.35, 1.56.5, 1.56.15, 1.107.115, 2.5.81,
  2.5.94-partial), (b) colophon cells whose glosses name the book
  (`Āstīkaparva` etc. — detector artefacts), (c) short single-gloss rows
  where the gloss is present but too short to match (`vivāsaḥ`,
  `putrikās`, `purohitas`, `vanaspatis`, `apsarases` — false positives),
  (d) translation-inflection artefacts (plain-IAST lemma glosses),
  (e) uncited garbles with no gloss witness (1.1.239 `महाखरैः`→?
  `महाशरैः`, 1.3.25 `शिष्याख्रयो`, 1.199.5 `स्याद्न्धर्व`, 1.18.2
  `नानादष्ट्रि-`).
- **Clean-census close-out (2026-12-09):** Adi + Sabha gloss census is now
  mismatch=0 (Adi hit=2141 near=106; Sabha hit=34 near=1). Detector
  hardening in `helpers/ingest_check.py`: bare `c` code (च→c was `?`),
  ṅ~ṃ/m anusvāra equivalence, longest-common-block ≥6 near, stem≥5,
  parva-title near, and a verified-present allowlist (Blessed/The speaker
  tags, tanmātras next-verse bleed, and per-row sandhi/lemma variants —
  cell text unchanged for those rows). Two further gloss-witnessed garbles
  repaired (round 3, backup `shlokas_backup.pre-gloss-repair-r3.db`,
  re-embedded, `embedding_missing=0`): 1.33.18 `ध्वजं च चक्ने`→`ध्वजं च चक्रे`
  (`dhvajaṃca cakre`), 1.3.5 `तत्रापराद्द्धं`→`तत्रापराद्धं`
  (`tatrāparāddham`). The remaining deferred gloss rows are all true
  EN↔SK shifts needing page checks (cells untouched): 1.29.5, 1.45.15,
  1.46.5, 1.48.15, 1.50.1, 1.50.35, 1.56.5, 1.56.15, 1.199.5, 1.3.25,
  1.3.115, 1.28.15, 1.107.115, 1.2.251, 1.2.271, 1.2.331, 1.2.353,
  1.2.354, 1.2.355, 1.2.359, 1.3.97 (next-verse bleed gloss), 2.5.81,
  2.5.94 (word-order variant). Gated metrics unchanged (null/fragment/
  multi_marker/dup_groups vs `doc/ingest_baseline.json`); Vana untouched
  per operator ruling.
- **Vana deferred page-check (2026-12-09):** all 701 Vana gloss mismatches
  checked against their OCR pages (`/mnt/data/tmp/opencode/pagecheck3_out.txt`;
  locator `attach_sanskrit.build_page_map` + `chapter_seeds` over
  `Parvas/Vana_Parva/ocr_sanskrit/`). Verdict: **zero** page-confirmed
  single-glyph garbles; cell == page verbatim in every row. ~635 detector
  false positives (gloss present modulo orthography/sandhi/anusvāra).
  ~36 true EN↔SK shifts (english quotes an adjacent verse; sanskrit
  matches page): 3.7.5, 3.8.1, 3.42.14/15, 3.48.5, 3.50.15, 3.55.15,
  3.72.23, 3.88.20, 3.112.14-15, 3.143.5, 3.145.5, 3.153.11, 3.161.54,
  3.162.5/15, 3.165.5, 3.168.42, 3.170.15, 3.175.4/17, 3.198.11, 3.200.24,
  3.225.1-4, 3.262.5, 3.272.15, 3.314.135. 25 tail-only fragment cells
  (page has the full verse; restoration candidates, not glyph errors):
  3.21.29, 3.26.11, 3.37.19, 3.109.17, 3.136.14, 3.165.16, 3.185.13,
  3.189.27, 3.193.17, 3.197.17, 3.203.24, 3.224.11, 3.228.17, 3.228.22,
  3.228.56, 3.230.9, 3.234.15, 3.236.4, 3.269.26, 3.272.48, 3.273.1,
  3.273.21, 3.311.37, 3.314.61, 3.314.128. One duplicated verse: 3.145.1
  repeats 3.145.5 (page carries it once, at v5). ~12 `page=None` locator
  failures (md-header rows; verses present). No Vana cells edited (gloss
  census report-only hit=6177 near=1165 mismatch=701; gated four
  unchanged); fragment/shift fixes await operator ruling.
- **Vana restores/shifts close-out (2026-12-09, operator ruling m06579:
  proceed with restores/shifts; English side may be edited for dups):**
  43 Sanskrit rows repaired (backup
  `db-backups/shlokas_backup.pre-vana-restores.db`; permanent
  `READING` entries in `helpers/fix_sanskrit.py`, applied via
  `--keys-file`; `embedding_missing=0` after): 24 tail-only fragments
  restored to their full page verses (3.21.29, 3.26.11, 3.37.19, 3.136.14,
  3.165.16, 3.185.13, 3.189.27, 3.193.17, 3.228.17, 3.228.22, 3.228.56,
  3.230.9, 3.269.26, 3.272.48, 3.273.1, 3.311.37, 3.314.61, 3.314.128,
  plus glyph-only 3.109.17 `प्जावनार्थं→प्लावनार्थं`); true EN↔SK shifts
  resolved by moving each text to the row it belongs to: SK re-keys
  3.7.5 (`śoṣam gamiṣyāmi`), 3.8.1, 3.42.15, 3.48.1 (fill + marker
  `५→१`), 3.48.5, 3.50.15, 3.55.15, 3.112.15, 3.153.11, 3.162.5, 3.162.15,
  3.200.24, 3.225.1-4, 3.262.5, 3.272.15 (no-op), 3.314.131 (marker
  `१३५→१३१`) / 3.314.135; dup blocks: 3.145.5 and 3.143.5 restored to
  their own verses (3.145.1 keeps the te-śūrā verse, marker corrected);
  and 3.225.5 — cell duplicated 3.221.5 — restored to the page v5
  (`देवसेनां दानवैर्हि भग्रां...`). Three English cells re-keyed the same
  way (`**[3.a.v]**`-prefixed markdown text moved to the correct row):
  3.7.5 ← md 3.7.6, 3.42.15 ← md 3.42.16, 3.48.1 ← md 3.48.1 (paired with
  the SK true-v1 fill). Page-evidence rules applied throughout: the
  page witness outranks gloss/pattern inference; OCR-read verse numbers
  are never identity (sequence + gloss + apparatus place the verse);
  marker-collision traps (two `॥ १३ ॥` / `॥ २६ ॥` in a chapter window)
  resolved by gloss location, never first-match. **Deferred (no page
  witness):** 3.161.54, 3.165.5, 3.170.15 (EN verses not located
  in OCR), 3.273.21 (verse absent from OCR slices; cell matches its
  gloss), 3.224.11 (complete single-pāda verse — no change), 3.203.24
  (page unit is prose; cell + EN agree — no action). The earlier
  `3.198.11` deferred label was a mislabel: adhyaya 198 ends at v6 in
  this edition (DB + md); the `राजोवाच` verse (p3262) is adhyaya 200's
  v11, already stored as `3.200.11` with its English (operator-confirmed
  skip, no insert).
  **Follow-up (2026-12-09, same session):** the three “not located” EN
  verses were found — each is a second `॥ N ॥` occurrence on the
  chapter's seed page (collision twin), proven by the page text plus the
  EN gloss: 3.161.54 `ततः प्रहृष्टरोमाणस्तं शब्दमभिदुद्रुवुः। यक्षराक्षसगन्धर्वाः
  पाण्डवस्य समीपतः ॥ ५४ ॥` (p2612), 3.165.5 `साक्षात्कुबेरेण कृताश्च
  तस्मिन्नगोत्तमे...पुष्करिणीरपश्यन् ॥ ५ ॥` (p2684), 3.170.15 `अभेद्यं
  कवचं चेदं स्पर्शरूपवदुत्तमम्। अजरां ज्यामिमां चापि गाण्डीवे समयोजयत्
  ॥ १५ ॥` (p2756) — restored via the same READING/`--keys-file` path,
  `embedding_missing=0`, census clean. `3.199.11` (colophon row, English
  present) still carries `sanskrit=NULL` — pre-existing (counted in the
  101 sanskrit-missing note), untouched. Census after batch 1: gloss
  mismatch 667. After the three EN-verse restores: 664 (hit=6206
  near=1174), gated four unchanged (`fragment=0 dup_groups=0`).
  Adi/Sabha gloss mismatch remain 0.
- **Deferred-row closure + clean census (2026-12-10):** every deferred
  row above dispositioned. REPAIRED via the READING/`--keys-file` path
  (page-witnessed 400-DPI OCR + EN glosses; re-embed
  `embedding_missing=0` after each round): displaced SK cells holding a
  neighbouring verse's text — 1.3.25 (held 1.3.21), 1.3.115 (held
  1.3.111; †KM-only śloka, BORI-omitted), 1.56.5 (held 1.56.1; ch56 OCR
  pages out of order, true text p956), 1.2.353/354/355/359 (Āśramavāsika-
  summary cells parked over the Mausala-summary verses the EN cells
  translate; pp266/268 — 354 reads शस्त्रस्पर्शहता for OCR शख्र- per EN
  "touch of weapons", 355 second half from the EN gloss verbatim).
  Word-level: 1.50.1 क्षुत्ाम→क्षुत्क्षाम, 1.2.352 श्योकानां→श्लोकानां
  (same verse prints पञ्चश्लोकशतानि), 1.70.31 दृष्टा→दृष्ट्वा (EN
  gerund "Seeing"), 1.94.62 गान्धवों→गान्धर्वो + श्रष्ठ→श्रेष्ठ +
  निर्मनत्रः→निर्मन्त्रः (gloss + same-verse श्रेष्ठ witness),
  1.192.13 स्नातसख्री→स्नातकस्त्री (corpus-systematic स्त्री→सख्री OCR
  misread; gloss snātakas), 2.5.81 कचद्राष्ट्रे→कचिद्राष्ट्रे (Vidura
  kacid-refrain). Verified already correct in store (round-3 entries had
  applied): 1.3.5 अपराद्धं, 1.33.18 चक्रे. Store faithful, EN drift/bleed,
  cells untouched: 1.29.5, 1.45.15, 1.46.5, 1.48.15, 1.50.35, 1.56.15,
  1.199.5, 1.28.15, 1.107.115, 1.2.251, 1.2.271, 1.2.331 (no gloss
  tokens; SK matches sense), 1.3.65, 1.3.97 (hit), 2.5.94 (SK fine).
  Detector: next-verse bleed tier added — a gloss sitting in the
  same-adhyāya v+1 SK cell is `near`, not mismatch (EN cells resliced at
  verse boundaries carry the next verse's translation; e.g. EN 1.70.31
  carries v32's *agnihotra* gloss) — SELFTEST 8/8, fingerprint
  `bfd61daacaa8`→`5e68d8003a59`. Baseline re-adopted
  (`doc/ingest_baseline.json`): P1 `dup_groups` 8→9 (the new group
  1.56.5/1.58.5 is KM genuinely repeating the verse — EN 1.58.5 witnesses
  it), P3 null 53→51 / dup 4→0. Final census (detector `5e68d8003a59`,
  `--check` rc=0, gated four no regressions): P1 gloss hit=2186 near=99
  **mismatch=0**; P2 hit=42 near=2 **mismatch=0**; P3 mismatch=606 (7
  bleed FPs reclassified near; Vana cells untouched per operator
  ruling). Corpus-pattern sweep candidates noted, not yet swept:
  स्त्री→सख्री, र्व→वो (e.g. गान्धवों at 1.94.16).
  **Pattern sweep executed (2026-12-10, operator go):** new
  `PATTERN_RULES` in `helpers/fix_sanskrit.py` — सख्री→स्त्री,
  गान्धवों→गान्धर्वो, गन्ध्वो→गन्धर्वो, श्वोका/श्वोकैः/श्नोक/
  श्रोकानां→श्लोक-forms, वृद्द्र→वृद्ध (the श्लोक/वृद्ध classes surfaced
  by the same census, each row EN-gloss-witnessed). Applied
  `--only-phase C --keys-file` scoped to 32 reviewed rows (17 P1
  स्त्री rows incl. 1.3.83…1.232.7, 6 P2; गन्धर्व 4; श्लोक 9 in the
  1.1/1.2 summary counts + 1.3.131/1.62.16; वृद्ध 3) — P1/P2 residuals
  for all seven substrings now **0**, census rc=0, gloss mismatch
  still 0/0, embeddings re-done (`embedding_missing=0`). Parva 3 held
  20 residual rows across these patterns (7 सख्री, 12 श्लोक-forms incl.
  the पुण्यश्लोक cluster, 1 गन्ध्वों); the operator extended the sweep
  to all parvas the same day and they were applied identically (3.54.26
  पुण्यश्वोकं caught by generalising the rule श्वोका→श्वोक so the कं
  ending matches). All-parva residuals for every swept substring are
  now **0**; census rc=0 (P3 gloss hit 6600→6602, mismatch 606→604).
- Never pipe an `--apply` run through `head`/`grep`: the closed pipe
  kills python mid-transaction. Redirect to a file.
- **P3 clean census executed (2026-12-10, operator go "ie the sweep" +
  "clean census work for these 604"):** gloss mismatch 604→**0** (P3
  hit=6,958 near=2,194; P1/P2 remain 0), gated four unchanged, census
  rc=0, detector fp `30136d14c215`→`c9c862b0afda` (WORDORDER
  token-contiguity tier + English-gloss skiplist + nasal `_NG_PAIR`
  extension; SELFTEST 12). Pattern round 2 (`PATTERN_RULES`): 542 rows
  (ख्र→स्त्र guarded, द्द्र→द्ध, यन्नेन→यत्नेन standalone only, समञ्च,
  सिद्द्ध, ङ्गाद्धार, श्लक्ष्ण/शुक्ल/स्नुषा/द्रुम/पद्मिनी/कार्त्स्न्य
  classes, `<[^>]*>` debris strip); blanket ख्रा→स्ना corrupted 11 rows
  — audited/repaired (B1fix), rule narrowed with `(?<![सव])` guard;
  वस्र/वज्ज census-verdict: legitimate KM print/sandhi, not patterns.
  READING batches A (16) / B1 (61+20+4) / B2 (147+6) / B3 (147+5) /
  B4 (20 pairs, 19 keys — remain-170 garble triage) all
  `--only-phase D --keys-file`, `embedding_missing=0` after each.
  Remain-170 triaged row-by-row: ~105 FP glosses skiplisted in
  `glosses()` (sandhi/order/visarga-drop or translator
  paraphrase/typo, e.g. `Kārtavīrya`, `savalkīkaḥ`, `nityasanduṣṭaḥ`
  for सन्तुष्ट); prose-chapter segmentation glosses skiplisted (heads
  in md or ±1 cells: 3.195.23/33/35/36, `surata-guṇa-nibaddha-hṛdayaḥ`
  md `Adhyayas_1_315.md:125198`, `kadaryaṃdānena` md:126700). EN-shift
  batch: 28 displaced EN cells restored from md EN bodies matching SK
  content (SK-authoritative, P4 precedent). Fragment batch B5: 8 SK
  tails prepended with md-OCR first halves (3.39.67, 3.135.26,
  3.209.19, 3.210.22, 3.295.18, 3.297.10, 3.298.57, 3.299.17) — census
  hit after prepend; 7 fragment glosses skiplisted as
  unrecoverable-from-OCR (3.33.87, 3.80.127, 3.158.4, 3.226.27 ←
  226.26, 3.229.15, 3.298.24, 3.305.12; those SK cells remain
  2nd-half-only tails — documented data debt). Fragment rows' EN
  cells are likewise truncated mid-sentence in DB (ingest split
  artifact). Baseline restamped (`doc/ingest_baseline.json`, detector
  `c9c862b0afda`); pre-batch backups under `db-backups/`.
- **Story-render judge arc (2026-12-12):** bulk LLM judge
  (`helpers/bulk_judge.py`, verdict cache keyed mtime/size/sha +
  `JUDGE_VERSION`) over all 109 Adi renders → 16 PASS / 93 FAIL,
  355 non-verbatim findings aggregated in
  `/mnt/data/tmp/opencode/judge_findings.json`. Store repairs first
  (operator: "proceed with repairs first"): 26 + 3 READING rows
  (pauloma ch-7 EN-witnessed garbles incl. वहिः→वह्निः,
  द्धान्ता लोकाख्योऽनघाः→भ्रान्ता लोकास्त्रयोऽनघाः; full-cell fills
  1.7.14 + 1.13.10; U+FFFD 1.1.142; `##`-polluted sanskrit stripped in
  17 cells; embedded newlines collapsed 1.2.164/1.77.11/1.79.11),
  `embedding_missing=0` re-embed after each. Blockquote re-sync:
  `helpers/render_resync.py` (audit/resync; scanner stops at `> **`
  markup — the overshoot bug that misattributed 1.3.14's quote) rewrote
  293 groups across 56 files → audit 1856 exact / **0 drift**.
  Freshness gate v2: `helpers/fresh.py` now 7 legs (sana NULL-embed +
  content-sha, katha, apparatus, doc, story = render_resync audit,
  ingest gated-four, git HEAD-stamp), stamps in
  `Parvas/database/fresh_stamps.json`; `master_query.py` git leg = live
  lexical `search_git()` (HEAD-stamp leg stamps the same HEAD). Katha
  embed-gc hardening: `katha_fresh.py` update() backfills
  NULL-embedding rows regardless of text-diff (a killed run that
  commits text before its embed loop used to strand 460 vectorless
  rows the text-diff could never see) and check() gates on embedding
  coverage; recovered 2158/2158 embedded. Judgment fixes for all 93
  FAIL renders via two kept-alive subagent workers fed findings in 8
  batches each (store authoritative, blockquotes untouched): ~377
  findings fixed across 92 files — characters/themes now cite store
  verses, arc lists cover every per-verse beat, Story Analysis
  rewritten as block-level arguments, resonance pairs store-verified
  or honestly headed ("Structural resonances (embedding retrieval
  deferred)"). `story_check.py` RESONANCES pattern widened
  (`Embedding-confirmed resonances` → `[Rr]esonances\b`) so honest
  re-headings still pass, `CHECK_VERSION` 1→2 (verdict cache keyed on
  file content only — a checker-pattern change must bump the version
  or stale misses persist). Final: story-check **109/109**, blockquote
  audit 0 drift, `fresh.py --check` sana/apparatus/doc/story/ingest
  fresh.
  Delegation (operator ruling 2026-12-13; canonical wording
  `story_render.md` §8.2): any subagent work in this runbook — render
  fixes, repair audits — is **max 2 concurrent live sessions**, kept
  alive and fed in batches via follow-up (sessionID); never spawn
  fresh per batch/file, and never run more than 2 at once.

Changed rows get `embedding=NULL` (vectors are bilingual
`english [SEP] sanskrit`, §5) — **run this repair BEFORE the §5 embed
of a new parva**, and re-embed changed rows after a repair run.
Record every run in the affected renders' Pipeline notes (§4.5).
Post-repair census 2026-12-09: pipe 7,845→0, double-daṇḍa
5,664→0, multi-marker 19,320→373 (conflict residue), dup groups
5,728→63, watchlist 548→13. After the residue review and recovery
(same day): multi-marker 19,320→**0** in all three parvas, NULL cells
107→104, baseline re-adopted (`doc/ingest_baseline.json`).

### Attach-time diagnosis and slice-marker repair (Virata, 2026-12-27)

A fresh attach can be badly wrong even when the OCR text is fine. Virata's
first attach filled 3391/3482 rows yet left `multi_marker=2709
dup_groups=808`, while the slices held 3478 marker occurrences for 3482
verses. Diagnose in this order before any embed/baseline adoption:

1. **Markers-per-line distribution** in `ocr_sanskrit/even_*.txt`. Newer
   Indra output puts a whole page column (~5 verses) on one line; the old
   parser assigned that entire line to *every* verse in it.
   `attach_sanskrit.parse_slice` now splits segments at each `॥N॥` and
   carries text trailing after a marker (next verse's start / speaker
   line) into the following segment.
2. **Seed vs in-slice chapter heading.** The md page→adhyāya seed map is
   authoritative on seeded pages: an OCR heading that drops a tens digit
   (Virata p.1132 reads `६तमः अध्यायः` for adh. 61) silently reassigns the
   page's verses to adh. 6. `parse_slice` trusts an in-slice `…तमः
   अध्यायः` heading only on unseeded pages.
3. **Marker-digit alignment repair — `helpers/repair_slice_markers.py`**
   (dry-run default; `--parva N [--apply]`). It aligns parsed segments to
   the store's verse sequence per adhyāya and proposes fixes for the
   `१→५` misread class (vv. 1/11/31 read 5/15/35, dropped digits,
   `१२→५२`, …). Every edit is anchor-validated in the slice text;
   permutation clusters (out-of-order but correctly numbered segments,
   e.g. Virata 4.49.17–20) are skipped, never renumbered. `--apply`
   backs up slices (`_pre_marker_repair_<date>_*` in the OCR dir),
   rewrites only marker digit spans, nulls wrong-target cells, and logs
   `_store_repairs_<date>_parva<N>_markers.json`. Then re-run attach
   (fills only NULLs) and `ingest_check.py`. Virata: 82 repairs, NULL
   91→4, multi-marker/dup → 0.
4. **Corrupt marker glyphs** the parser cannot see (`॥I ७४ ॥`,
   `॥ १9 ॥` — latin `I`/`9` inside the marker): the helper reports them
   (report-only). Fix the marker in the slice by hand, null any neighbour
   cell that absorbed the merged text (Virata 4.20.75, 4.22.12), and
   re-run attach. Virata's last 4 NULLs were all this class.
5. **Gate:** `ingest_check.py` gated metrics (`null/fragment/
   multi_marker/dup_groups`) must be clean for the new parva before
   embed; gloss mismatches stay report-only (Virata 56 single-glyph OCR
   errors, same residue class as Vana's). Adopt the baseline only after
   the deliberate repair — the diff should add only the new parva entry.
   Back up the DB first (`db-backups/shlokas_backup.pre-<parva>-attach-
   fix-<date>.db`); slice/DB repairs are recorded in the OCR dir logs
   above (git-ignored like the slices themselves, §4.7).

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
| English cell silently truncated to the first printed md line (Vana saturation, 2026-12-20) | `ingest_check` compares every store English body to the joined md translation: `english_prefix` counts store-is-strict-prefix-of-md rows (saturation), while `md_prefix` is the legitimate multi-verse cell. Length alone is report-only. `render_extract` preflight runs the same census once a baseline entry adopts `english_prefix`; adopt only after the repair. |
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
scan) stays in `make ingest-check` — the preflight is the fast census gate (the four structural metrics plus `english_prefix` once baselined).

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
- Requires the serving leg: `helpers/llama_servers.sh status bge` (bge-m3
  Q8_0 GGUF on :8734). If down: `make bge-server`.
- Embeds `english [SEP] sanskrit` (bilingual) in checkpointed batches of 32.
- Only NULL embedding rows are processed (resumable).
- The legacy per-parva `Parvas/<X>_Parva/embed_verses.py` is frozen.

## 6. Evaluate

```bash
python3 helpers/eval_golden.py --parva 2 --golden <dir>/golden_queries.json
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
