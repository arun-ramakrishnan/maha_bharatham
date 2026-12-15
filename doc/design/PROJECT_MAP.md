# Mahābhārata Study — Project Map & Architecture Notes

Status: working notes, 2026-12-06. Covers the Ādiparva pilot (this repo of
work) and the path to scaling across the whole epic (>50K ślokas).

---

## 1. Sources & Artifacts (what exists today)

### Primary source
- PDF: `/mnt/scratch/sync/Books/Sanskrit/MahaBharatha/Adi Parva/Adhyayas_1_260.pdf`
  - 4,523 pages (letter), born-digital LaTeX (Producer `xdvipdfmx`).
  - Bilingual facing-page edition: even pages = Sanskrit (Devanāgarī),
    odd pages = English.
  - Southern / Kumbhakonam (Dākṣiṇātya) recension, verse-by-verse collated
    against the BORI Critical Edition (Pune); commentary apparatus:
    Nīlakaṇṭha (Bhāratabhāvadīpa), Vādirāja (Lakṣālaṅkāra) / Madhva,
    Devabodha (Jñānadīpikā), Arjunamiśra, Sarvajñanārāyaṇa, Vimalabodha.
  - Scope: Parva I Ādiparva, 19 upaparvas, 260 adhyāyas,
    10,961 canonical units (front-matter claim; "ślokas" counting varies by
    recension — BORI CE verses differ from Kumbhakonam numbering).
  - API details: `pdfinfo` shows Title/Author/Creator; no text-layer
    problems on odd (English) pages; even pages have a broken font mapping
    that yields U+FFFD replacement chars via `pdftotext` and
    `pymupdf4llm` (see §3).

### Extracted artifacts (all under `/home/arun/Research/sanathanam/Parvas/Adi_Parva/`)

| File | Size | Meaning |
|---|---|---|
| `pdf_pipeline/Adhyayas_1_260.md` | 5.98 MB | full `pdf_conv_md.py` markdown, bilingual (Sanskrit even pages with U+FFFD garbage, English prose, apparatus) |
| `pdf_pipeline/Adhyayas_1_260.json` | 7.10 MB | same content as JSON (per-page?) |
| `pdf_pipeline/Adhyayas_1_260.verify.json` | — | self-verification report (see §3) |
| `pdf_pipeline/images/` | 4,493 files | per-page figure captures (`Adhyayas_1_260_pNNN_imgNNN.jpeg`) |
| `adi_parva_pdftotext.txt` | 9.86 MB | raw `pdftotext -enc UTF-8` fallback (same U+FFFD issue on even pages) |
| `deepseek_transcript.md` | 468 KB | DeepSeek shared chat, 118 messages, threaded/ordered |
| `deepseek_share.json` | 691 KB | raw response from DeepSeek share API |

### DeepSeek shared-chat recovery (do this again for other chats)
- The public share URL is a JS shell; fetching it with curl returns a
  CloudFront 403 unless you send browser User-Agent + Referer.
- Working endpoint (no auth):
  `GET https://chat.deepseek.com/api/v0/share/content?share_id=<id>`
  with headers `Accept: application/json`, `Referer: https://chat.deepseek.com/`,
  browser UA. Returns `{data.biz_data.messages[]}`, each with `role`,
  `fragments[]` (`type`: REQUEST/RESPONSE/THINK/SEARCH/TOOL_*/FILE/TIP),
  `parent_id`, `inserted_at`.
- `extract_deepseek.py` (temp probe, not yet kept) reconstructs the tree
  from `parent_id` and writes ordered `## ROLE (id=N)` markdown.

---

## 2. The numbering/naming model (why the chat's citations drifted)

The DeepSeek chat cites "1.1.241–250" for the Hiḍimba/Bakāsura story
(id=120). **That is wrong for this source** — the shared AI invented the
range. In the Kumbhakonam edition:

- `[1.1.N]` = verse N of adhyāya 1 (Anukramaṇikāparva), which is a
  *table of contents* of the whole epic, not the story. Verses 1.1.241–250
  there are Dhṛtarāṣṭra's lament + Sañjaya's consolation (see §5).
- `[1.2.N]` = Anukramaṇikā's **second** adhyāya (same upaparva), also
  table of contents (e.g. `[1.2.44]` mentions Haiḍimbaparva, `[1.2.106]`
  Hiḍimba's slaying, `[1.2.108]` Baka).
- The real stories: **Haiḍimbaparva** ≈ adhyāyas 161–170 (Hiḍimba
  slaying ~1.164; Ghaṭotkaca birth mention 1.63.72, 1.61.26);
  **Bakavadha** ≈ 171–178 (Ekacakrā; 1.171 mendicancy + Brāhmaṇa's
  lament; 1.172 wife offers herself; 1.173 daughter's plea & little son;
  1.174 "Kuntī Inquires & the Brāhmaṇa Tells of Bakāsura" — verse
  counts 31; 1.175 Kuntī offers Bhīma; 1.176 Yudhiṣṭhira's alarm &
  Kuntī's Dharmaśāstra; 1.177 "Bhīma Devours Baka's Feast & Slays the
  Demon" — 86 verses; 1.178 pacification + celebration). Upaparva names
  from `[1.2.44]` apparatus. (Cross-checked 2026-12-06 against
  itihasa.io adhyāya list: 174 & 177 there too; the shared DeepSeek
  chat's "1.1.249–250 = Bakāsura" is hallucinated — 1.1.x is
  anukramaṇikā.)

### Recension numbering (critical!)
- Edition verse tags are **Kumbhakonam (Southern)** numbering.
- BORI Critical Edition uses different numbers: e.g. Kumbhakonam
  1.1.241 = BORI CE 1.1.157; 1.1.245 = 1.1.161; 1.1.246–250 shift by
  half a śloka (hemistich phase shift; some Kumbhakonam-only hemistichs,
  e.g. 1.1.246c-d = "Kumbhakonam Vulgate only" per apparatus). The
  apparatus prints `[BORI CE 1.1.X]` tags inline.
- So: **never mix** Kumbhakonam and BORI numbers in one citation; always
  state which system. The chat's "300 shlokas in 1.1" (user id=7) and our
  count (304 in this edition) differ for the same reason.

### Naming choices (user's preferences, kept across the project)
- Not "Vulgate" — use **Southern / Kumbhakonam recension**.
- **Sarpa Satra** (not "snake sacrifice"); **Dvijas** (not "twice-born");
  **O** only when that's what the text genuinely says; no Christian/Greek
  framing ("tragedy", "victorian comedy" rejected); direct Sanskrit quotes
  in original script, not ITRANS.
- Transcriptions: Hiḍimba/Hiḍimbā, Ghaṭotkaca, Ekacakrā, Baka/Bakāsura,
  svayaṃvara, Vaiśampāyana, Sañjaya (son of Gavalgaṇa), Dvaipāyana.

---

## 3. PDF pipeline status (the repo's `pdf_conv_md.py`)

Run:

```bash
.venv/bin/python3 helpers/pdf/pdf_conv_md.py \
  "<source.pdf>" <outdir> --max-pages 5000
```

- `--max-pages 5000` required: default cap is 200; this PDF is 4,523 pages.
- Local engine `pymupdf4llm` (2.2) handles the odd (English) pages.
- **Verification FAILED** for the full run:
  - `doc_coverage 0.4667` (< fail threshold 0.5)
  - `missing_numbers_count 363`, `small_number_noise_count 44`
  - `missing_wikilinks: 0` ✓, `md_json_mismatch_pages: 0` ✓
  - per-page coverage high on normal pages (e.g. page 2: 0.9919;
    page 100: 0.9949)
  - root cause: even (Sanskrit) pages extract as U+FFFD garbage → very
    low word counts → coverage drags below threshold, and page/link
    numbers get mangled. Not a pipeline bug; a font-mapping issue in the
    PDF source.
- **Fix confirmed**: re-run the Sanskrit-only pages with Indra OCR:

  ```bash
  .venv/bin/python3 helpers/pdf/pdf_conv_md.py page100.pdf page100_md \
    --engine indra --no-images
  ```

  - `--engine indra` = in-process ONNX Runtime OCR (models ~76 MB, first
    run downloads from HF; `INDRA_OCR_MODEL_DIR` to cache offline).
  - Result: clean Devanāgarī with verse numbers (`॥ २४१ ॥` etc.),
    `verify WARN` coverage 94.7–94.9% (no FAIL).
  - So: full clean bilingual pass = local engine on odd pages + Indra on
    even pages (parity-split), then merge per spread.
- Runtime: full 4,523-page local pass ≈ 12 min single job
  (16:51→17:02); Indra adds <1 s/page for the ~2,260 Sanskrit pages.

---

## 4. Scaling to >50K ślokas (the whole Mahābhārata)

Each parva is an 18-ish PDF (Adi = 260 adhyāyas ≈ 10,961 units; the other
17 parvas ≈ 40K+ units; Mahābhārata total ~100K ślokas in the vulgate
counts, ~75K in BORI). Plan:

1. **Per-parva ingestion**: one `pdf_conv_md.py` run per PDF, with
   `--max-pages 5000+`, parity-split OCR (see §3).
2. **Normalized storage**: one canonical JSON/DB row per *verse unit*
   (Kumbhakonam number + BORI CE number + upaparva + adhyāya +
   Sanskrit text + English text + apparatus). The verify.json already
   gives per-page coverage per unit to catch OCR gaps.
3. **Embeddings / search (resolved 2026-12-07)**: hybrid pattern adopted —
   `helpers/sana_query.py` (semantic + typed-key exact over verses),
   `helpers/katha_query.py` (semantic over story renders), `helpers/doc_query.py`
   (lexical v1 over docs), all under the federated `helpers/master_query.py`
   with `helpers/fresh.py` as the composite freshness gate (`make search-fresh`).
   (Historical options, kept for provenance:)
   - Option A: sentence-embeddings over the cleaned verse text (Sanskrit +
     English) in a vector store for semantic recall (repo pattern:
     `helpers/misc/master_query.py` federated index).
   - Option B: existing repo SQLite/duckdb FTS (like `convo_search`/`doc_search`)
     — cheaper, enough for exact/lexical lookup of verse numbers, names.
   - Option C: hybrid (FTS for names/numbers, vectors for "feel" queries).
   - Also relevant: `helpers/research/company_query.py` "typed-key exact"
     pattern → verse-number keys (`1.1.241` → row) without fuzzy search.
4. **Better OCR rendering (deferred decision — ask user)**:
   - Current: Indra OCR (in-process) works; consider higher DPI
     (`--dpi`, engine default 200) or a second pass only where verify
     fails (<95%).
   - The even-page font problem might be fixable in the PDF itself
     (fonts not embedded correctly) — worth a look before OCR-heavy
     approaches; if fixable, local engine suffices for everything.
5. **Human-in-the-loop**: keep the "story format" layer as a generation
   step on top of the DB (no bespoke storage); the shared-chat recovered
   transcript pairs with each adhyāya.
6. **Risks/notes**: BORI-vs-Kumbhakonam verse drift means any
   cross-references must be stored in both numberings; commentary pages
   are dense (low word-coverage pages); images (4.5K per parva) are
   mostly decorative — separate from text ingestion.

---

## 5. Worked example — 1.1.241–250 (what the chat got wrong)

Source of truth: `pdf_pipeline/Adhyayas_1_260.md` lines ~4587–4682
(English) + OCR-clean page 100 / page 102 (Sanskrit). Actual content:

- 1.1.241: Gāndhārī pitied — stripped of sons/grandsons; hard deed done
  by the Pāṇḍavas; unrivaled kingdom won again.
- 1.1.242: only ten survive — three Kaurava-side, seven Pāṇḍava-side;
  eighteen akṣauhiṇīs slaughtered.
- 1.1.243: darkness spreads; bewilderment; no awareness; mind reels.
- 1.1.244: Dhṛtarāṣṭra collapses in a swoon; revives; addresses Sañjaya.
- 1.1.245: wants to relinquish his life-breaths; sees no fruit in life.
- 1.1.246: Sauti — the wretched lord sighs like a serpent, faints again.
- 1.1.247: Sañjaya (son of Gavalgaṇa) speaks words of profound import.
- 1.1.248: Sañjaya — "you have heard of men of mighty resolve/strength".
- 1.1.249: as Dvaipāyana (Vyāsa) and Nārada spoke — born in royal
  lineages, endowed with every virtue.
- 1.1.250: conversant with celestial weapons, rivaling Indra, conquered
  earth through dharma, sacrificed with rich fees.

So: the user's shared chat's "241–250 = Hiḍimba/Bakāsura" is a
**hallucinated citation**; the real Hiḍimba/Bakāsura episodes live at
adhyāyas 161–177 (see §2). This document exists so future work never
has to rediscover that.

---

## 6. Open questions (for the next conversation)

- Embeddings? (A/B/C above) — needed for "semantic recall" across 50K
  ślokas; decide before building the normalized store.
- Better PDF conversion? — try fixing the even-page font mapping first;
  else run full Indra pass on even pages.
- Per-parva parallelism (each run is independent; 18 parvas ≈ hours).
- Keep images? (4.5K/parva; ~120 MB; mostly decorative).
- Archive the DeepSeek chat (already done) for every other parva.
