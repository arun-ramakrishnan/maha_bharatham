# Search enhancements — design note (2026-12-07)

Status: proposal for review. Baselines: Adi MRR@10 = 0.536 (9/14),
Sabhā MRR@10 = 0.338 (4/8) after the rowid fix + multi-marker split.
Findata's federated search runs 0.8+ — the gap is structural, not a
server/model fault.

## 1. Why we miss (diagnosis from the eval misses)

Observed miss classes (all four Sabhā misses + Adi misses):

1. **Verse-boundary anchoring** — the golden query describes a plot beat whose
   *action* completes in the next verse(s) (e.g. Karṇa strip order at
   2.90.36 vs the act at 37+; Kṛṣṇa's discus severing at 2.70.50 vs the
   blow at 51+). Whole-verse embeddings blur the beat: the setup and the
   payoff live in the same vector.
2. **Entity/name-heavy queries** — Śakuni, Karṇa, Draupadī, Śiśupāla:
   semantic vectors dilute proper names; lexical (ILIKE) would catch them
   exactly.
3. **Long-verse dilution** — verses run 40–100+ words; a single mean-pooled
   vector averages distinct clauses into one mush.
4. **Cross-chapter drift** — top-10s wander to adjacent adhyāyas that share
   vocabulary (e.g. Nārada hall miss → 39.x/102.x).

## 2. Enhancement ladder (P1 → P3)

### P1 — no new serving, immediate

1. **Hybrid lexical + semantic with RRF** (findata pattern). Lexical
   (ILIKE over `english` + `sanskritrit`) produces its own top-k list;
   semantic produces another; fuse with RRF (k=60). Fixes class 2/4.
   Cost: ~30 lines in `sana_query.py`/`master_query.py`.
2. **Chunk-level vectors.** Split each verse into hemistichs (॥ halves)
   and sentence units on danda/period; embed each chunk; store
   `verses_chunks(parva, adhyaya, verse, chunk_no, text, embedding)` in a
   new table (or side JSON per parva). Query matches the exact beat → fixes
   class 1/3. Keep whole-verse indexing as a fallback; chunk hit maps back
   to the verse. Est. rows: Adi ~22k, Sabhā ~9k.
3. **Query-side alias expansion.** A small canonical-name map (Karṇa /
   Karṇasya, Śiśupāla / Śiśupālasya, Duryodhana / Suyodhana, …) from the
   BORI/KM names in the apparatus. Expand query → 2–4 variants, embed each,
   take max similarity. Fixes transliteration variance (class 2).

### P2 — add a reranker (ONNX, no new server)

4. **Cross-encoder rerank.** We already run ONNX in-process (Indra OCR).
   Add a bge-reranker-base (or multilingual MiniLM) cross-encoder: score
   the top-50 cosine candidates (query, candidate text), rerank. This is
   the single largest expected lift on rank position (class 1/4).

   **Go/no-go (decide on post-chain matrix numbers).** A scratch harness
   over the md corpus (2026-12-07, golden banks 30q/parva) measured the
   *lexical leg alone* at MRR@10 0.844 (Adi) / 0.900 (Sabhā, word+stop
   variant) — raw-substring (the serving `_lexical_leg` shape) measured
   0.844/0.873 and stopword/word-boundary deltas were within noise. The
   bar for a cross-encoder is therefore high: build only if it beats the
   fused champion by ≥0.05 strict MRR@10 on the 30q banks at ≤1 s/query.
   Cheaper first step: per-leg RRF weights (lexical ≥ cosine) explored
   before any new model is added.

   **Serving-default law (operator, 2026-12-08): retain the hybrid,
   wlex=2.** Lexical-only outscoring equal-weight RRF on the banks is a
   *bench* fact, not a serving verdict — the golden queries are store-
   vocabulary-anchored, which flatters term overlap; real complex/
   multi-clause queries need the semantic leg, and the hybrid scores
   nearly as well while covering that traffic. Final ruling (same day):
   serving default is the **champion shape at wlex=2** (lexical votes
   2×: Sabha 0.883 strict / 0.933 ±2 vs 0.850 equal-weight; Adi cost
   −0.006, noise) — the parvas ahead are Sabha-shaped (councils,
   dialogue), so the weighted fusion is the right default. `--wlex`
   exists in sana_query, master_query and eval_golden alike; 1.0
   restores equal vote.

### P3 — metric honesty + fusion growth

5. **Eval contract**: report both strict MRR and `--window 1` MRR
   (accepting the verse ±1 as a hit), so boundary-label noise is measured,
   not hidden. Grow the golden set beyond 14/8 queries for statistical
   power.
6. **Cross-leg fusion**: once Sabhā stories are rendered, `master_query`
   can RRF across sana+katha legs — interpretation evidence (our own
   stories) reinforces scene hits.
7. Multi-representation: index English and Sanskrit vectors separately and
   fuse per-leg with max-score (golden queries are English, so weight en).

## 3. Sequencing

- P1.1 + P1.2 + P1.3 first (no new model, reuses :8734, pure duckdb
  tables + RRF). Target: Sabhā MRR 0.338 → 0.5+.
- P2.4 next (ONNX reranker; ~1–2 min per 50-candidate query on CPU).
- P3 last (eval window + fused legs).

Implementation units: helpers/rerank.py, chunk table build in
`normalize_verses.py` or a new `chunk_verses.py`, RRF fuser in
`sana_query.py` + `master_query.py`, `--window` flag in
`eval_golden.py`.

## 4. Measured matrix (2026-12-07, Sabhā golden, bge-m3 :8734)

MRR@10 over the 8 Sabhā queries (strict = exact verse key):

| cell | MRR@10 | hits |
|---|---|---|
| pure cosine (pre-P1 baseline) | 0.338 | 4/8 |
| cosine + aliases | 0.344 | 4/8 |
| RRF cosine+lexical (k=60) | 0.495 | 6/8 |
| RRF + aliases | 0.560 | 6/8 |
| chunks (cosine over shloka_chunks, 4,389 rows) | 0.400 | 5/8 |
| RRF + aliases + chunks | **0.594** | 6/8 |
| RRF, window ±2 | 0.495 strict / **0.549** | 6/8 strict, **8/8** windowed |
| RRF + aliases, window ±2 | 0.560 strict / 0.601 | 6/8 strict, 7/8 windowed |
| RRF + aliases + chunks, window ±2 | 0.594 strict / **0.653** | 6/8 strict, **8/8** windowed |

Reading:
- The lexical leg IS the lift (RRF +0.157 over cosine). Aliases add
  little alone (+0.006) but +0.065 fused with RRF — variants feed the
  cosine leg before fusion.
- Chunk vectors alone beat whole-verse cosine (0.400 vs 0.338) and add
  +0.034 on the full stack (0.594, best strict MRR; target 0.5+ met).
- The verse±2 window converts every remaining miss: all three stubborn
  misses (discus 2.70.50, Śakuni 2.75.21, strip 2.90.36) land within 2
  verses of the described beat — boundary anchoring, exactly class 1.
- Full stack + window (0.594 / 0.653, 8/8 windowed) is the champion
  serving shape. One caveat the window±2 rows expose: aliases alone
  REGRESSED the Śakuni query (2.75.21) from a windowed hit to a total
  miss (0.549 8/8 → 0.601 7/8) — the variant embedding drifts that
  query away from its verse; the chunks leg recovers it (8/8 again).
  If a future query regresses under aliases, try the alias-free stack
  before tuning the alias groups.
- P3.6 landed as `master_query --fuse`: cross-leg rank-RRF (k=60) over
  sana+katha+doc+git top-k's in one list; a story-section hit (katha,
  analytical vocabulary) and its anchored verse (sana) surface
  together.
- Adi note: Adi MRR 0.536 was measured on the legacy per-parva store;
  the unified store is bge-only now — re-baseline Adi when its fill
  lands. Sabhā re-baseline on the renamed store reproduces 0.495
  exactly (RRF row).

## 5. Text-quality arc: truncation bug, re-slice, re-embed (2026-12-07 evening)

Discovery while rendering 1.7.1–20: store `english` = FIRST PRINTED LINE
per verse (~125 chars; 10,830/10,961 Adi rows < 200 chars) — ingestion
sliced the translation at the first newline. The md spreads and the
pdftotext source carry the full text.

Repair (`helpers/fix_english_reslice.py`, run 3× as regex gaps closed):
- Source: `render_extract.parse_md` joins verse blocks from the md
  spreads; verse keys match `**[p.a.v]**` with optional in-bold speaker
  (`**[1.85.10] Aṣṭaka said:**`) and `_†_` apparatus spill prefixes;
  chapter-end colophons (`**_Thus ends…`) terminate the block.
- Coverage: 15,344/15,344 rows (0 absent). Guards: never shorter than
  old (−10 tolerance) — 871 old rows kept (pre-md ingestion held a
  better join for some chapters, e.g. 1.1.1 = 1,182 chars, complete);
  ~300 colophon tails trimmed; 21 residual "Thus ends" mentions.
- `render_extract.py` is permanent tooling: `--parva N --adhyaya N
  --lo M --hi K` prints full EN + per-verse SK (OCR ॥ न ॥ slices within
  chapter page bounds) for render composition — the 3–4 min render path.

Re-embed chain (logs/reembed_chain2.sh, .exit marker): verses parva 0
(15,344 rows, 480×32) → **Adi chunks first** (operator: reading position
1.7+) → Sabha chunks. katha re-index NOT needed (rebuild5 current).
Matrix §4 numbers were measured on truncated-text vectors — re-run the
cells on the grown golden sets after the chain lands.

Serving defaults flipped to the champion shape BEFORE fresh numbers:
`sana_query`/`master_query` default `--rrf --aliases --chunks` on
(BooleanOptionalAction, `--no-*` opt-outs); chunk leg auto-detects
`shloka_chunks` population. Re-verify after the chain — if fresh
numbers demote a leg, flip the default back before anyone internalizes
new behavior.

Golden sets grown (md-derived, in-text verified): Sabhā 8→22, Adi
14→21. New query classes: multi-verse events (expected lists), alias
targets (Ajātaśatru 2.86.25), boundary beats. Numbers across old/new
sets are not comparable — run both-sets baselines post-chain.

## 6. Efficacy test + the apparatus gap → P4 slices (2026-12-08)

**Efficacy test** (operator: "trace the lineage/life of Cyavana and tell
me the whole story"): 8 probes, federated sana+katha. Verdict: rank-1
correct on 4/6 phrasings (birth 1.6.2–3, purity 1.7.26, genealogy
1.5.9/1.8.1–2, recap 1.67.45); the katha leg surfaced our own renders;
exact-key fetch clean. Two miss classes found, both structural:

1. **Story-unit queries fall outside verse content.** "Sukanya pierces
   the anthill" → noise (0.65-sim Śakuni verses). Root-caused: the
   Saukanyopākhyāna is NOT in this edition's Ādi body — the translation's
   own apparatus note (`adi_parva_pdftotext.txt:12269`) cross-references
   it to **3.122–125** (parva 3). The store is complete: 260/260 Adi
   adhyāyas, 10,961/10,961 embedded. The catalog verses (1.2.170–171)
   document the promise and retrieval surfaced them correctly — the
   answer existed only in editorial prose, which no index covered.
2. **IAST spelling variance kills the lexical leg.** First census greps
   (`Saryat`) missed `Śaryāti`; only a full `kany` sweep settled it. The
   lexical leg is exact-substring: `Kṛṣṇa`≠`Krsna`, `Śaryāti`≠`Saryati`.

**Concession (operator pushback, verified)**: for *verse-moment* recall
the existing verses+chunks suffice — "sighs like a serpent"/"faint" hit
1.1.246 directly; the KM verse English is already explanatory. New
tables are NOT for that. The gaps are story-unit navigation,
cross-references, and editorial knowledge — all outside verse text by
construction.

### P4 slices

**P4.1 — folded lexical leg (code-only). LANDED 2026-12-08.** Stored
diacritic-stripped `english_folded` (NFD, combining marks removed) on
`shlokas` (all 15,344 rows); query side folded in `_lexical_leg` /
master_query lexical SQL + exact path → `Śaryāti`==`Saryati`,
`Kṛṣṇa`==`Krsna`. `name_aliases.py` extended (cyavana/chyavana,
sukanya/saukanya, saryati/sharyati groups). DESIGN LAW: folding is
ENGLISH-ONLY — NFD-strip destroys Devanagari matras, `sanskrit` stays
exact-match. Smoke: bare `sukanya` exact now hits 1.2.170 + 1.8.1
(was 0.65-sim Śakuni noise); folded lexical leg returns 1.63.13 for the
`Śayyāti` spelling variant. No new table; no server work.

**P4.2 — apparatus leg (~4.3k prose sections; operator-approved embed
pass).** The raw sources carry translator/editorial apparatus beyond the
verses: per-spread summaries (`1.2.169–170 (Title): prose…`,
`adi_parva_pdftotext.txt` 4,312 lines) + chapter-opening summaries.
Parse → `apparatus` table in `Parvas/katha.duckdb` (prose-section store;
`katha_fresh --apply` rebuilds only `sections`, so the table survives
rebuilds; writes stay inside the one-writer law) → embed granite :8733
into `embedding_granite FLOAT[384]` (operator ruling 2026-12-08: apparatus
rows are long prose, where bge-m3 ran at 0.2–0.4 rows/s; granite measured
2.2–7.7 rows/s, and the bge apparatus column was dropped) → fuse as a
serving leg whose query vector comes from :8733. Content class no verse-derived table
can carry: cross-parva pointers (the 3.122–125 case), recension notes
(†, Kumbhakonam-vs-BORI), plot-level abstractions.

**P4.3 — upaparva attribution (metadata, no embeddings).** Range map
(upaparva → adhyaya_lo/hi) parsed from the Parvasaṅgraha catalogs;
annotate verse hits with their upaparva; "which upaparva" becomes a join,
not a search problem.

**Per-parva ingest contract (future parvas).** The ingest is
parva-parameterized: `apparatus_fresh.py --parva N` discovers
`Parvas/<X>_Parva/<x>_parva_pdftotext.txt`, parses with layout-drift
guards, `--check` prints counts + samples BEFORE `--apply`; rows are
tagged `parva=N`; resume via `WHERE embedding IS NULL`; serving filters
by parva only when asked — a new parva needs (1) the raw dropped in its
dir, (2) `--check` → `--apply` → one serial embed pass. No serving-code
changes. Sabhā's raw now exists (`Parvas/Sabha_Parva/sabha_parva_pdftotext.txt`,
2,689 rows, applied 2026-12-08).
Procedure: `doc/procedures/apparatus_index.md`.

## 7. Apparatus quality pass — eval harness, score space, serving fixes (2026-12-08/09)

The P4.2 apparatus leg shipped on plumbing evidence (two-query smoke).
This pass puts a measurement under it and fixes what the measurement
exposes. Procedure detail lives in `doc/procedures/apparatus_index.md`;
this section records the design findings and decisions.

**Eval harness.** `Parvas/Adi_Parva/eval_golden.py --apparatus` scores
`Parvas/katha.duckdb` → `apparatus` on `embedding_granite` (384-d,
:8733), reusing the verse eval's top-10/MRR code with `--rrf` /
`--lex` / `--window` / `--aliases` semantics intact. Golden set:
`Parvas/katha_golden.json`, 41 hand-verified anchors
(`[parva, kind, adhyaya, verse_lo]`; 26 initial + 15 added mid-pass).
Queries are deliberately name-free paraphrases — a hard regime, since
real queries carry the proper nouns the lexical leg latches onto. Two
metrics because rows overlap (a chapter row, its spread rows and its
commentary rows describe the same passage): **strict** (exact row in
top-10) and **adhyaya±1** (`--window 1`, any row of the same passage
counts). 41 anchors detect a big win; they do not license weight
tuning — if tuning starts, the set must grow to ~60–80 and split
tune/holdout first.

**Was granite a downgrade from bge? No evidence of it.** Like-for-like
A/B on the only surviving bge sample — Adi subset, 6 anchors, 6,785
rows (the pre-drop backup `Parvas/db-backup/katha_backup.pre-bge-drop.db`
is the sole holder of bge apparatus vectors): strict 0/6 for both
models; adhyaya±1 MRR granite 0.667 (hit@1 3/6, hit@3 5/6) vs bge
0.565 (hit@1 2/6, hit@3 4/6). Chapter rows never win outright under
either model — concrete spread rows beat abstract chapter rows on
paraphrase queries. Small sample, stated plainly; no full-corpus bge
baseline exists or can be reconstructed without a re-embed.

**41-query results (live store, verified identical to backup):**

| config | strict MRR@10 | adhyaya±1 MRR@10 |
|---|---|---|
| plain cosine | 0.038 (4/41) | 0.293 (24/41, dedup) |
| + RRF fusion (lexical ×2.0) | 0.150 (8/41) | 0.416 (27/41) |
| whitened cosine alone (offline) | 0.099 (8/41) | 0.344 (25/41) |

On the original 26 anchors the same pattern: plain 0.051 / 0.340 →
RRF 0.199 / 0.465. **Lexical fusion is the dominant lever**, not the
embedding model and not dedup alone (dedup: 0.289 → 0.293 — flat on a
top-hit metric, but it buys top-3 breadth the metric cannot see).
Mean-centering alone *hurt* ±1 (0.289 → 0.240); full PCA whitening
helped (strict hits 4 → 8). A chapter-row boost (+0.01…0.05) did
nothing — a row hundreds of places back is not lifted by a tie-break.
The verse leg, untouched by all of this, re-baselined at Adi golden
MRR@10 0.578 (23/30).

**Diagnosis: score-space compression.** Apparatus rows sit in a tight
cosine band (~0.83–0.87) — anisotropy from mean-pooling long prose —
so rank is decided by noise. The findata-graph corpus names the same
disease twice: "the space is anisotropic, so no threshold works"
(`doc/local/engineering/emeans_algorithm.md:373`, findata repo) and
"short generic texts sit near the centroid"
(`helpers/maintenance/rebuild_git_search.py:114`) — the second is
exactly why chapter rows lose. Two findata candidates were checked and
closed: granite is **symmetric with no instruction prefixes**
(`doc/local/evaluations/emb_gemma_assessment.md:5`;
`helpers/core/local_embedder.py:86-88`) — the prefix lever (worth
MRR 1.000 → 0.880 on gemma when omitted) does not exist here; and an
e-means/cluster search leg was measured in findata §8 and loses to
plain cosine (covers 64.2% of corpus; its unique hits are the
worse-matched part) — verdict there was "no leg", and it stands.

**Landed serving fixes (2026-12-09, no re-embed):**
- **Dedup by (parva, adhyaya)** in `helpers/master_query.py`
  (`search_apparatus`) and `helpers/sana_query.py` (`_apparatus_note`):
  top-3 shows three different passages, not three views of one.
- **Alias variants on the apparatus query vector** in
  `master_query.py`: granite embeddings of every `name_aliases`
  variant, max-over-variants scoring like the verse leg. (The
  `sana_query` context block still embeds the raw query only.)
- Eval gained `--dedup` to score the serving configuration honestly.

**Open decisions, in order:**
1. **Land whitening?** Offline it is the best pure-cosine config
   (0.344 vs 0.289 ±1). Landing means storing the corpus centroid +
   PCA rotation and transforming query vectors at serving time (or
   transforming stored vectors) — a small schema/serving change, and
   it should be fused with the lexical leg, whose interaction with
   whitening is unmeasured. Needs an explicit go-ahead; the transform
   must be recomputed on every apparatus re-embed.
2. **Kind gate**: retrieve chapter rows on title text alone, since
   their short abstract prose collapses to the centroid.
3. **Cross-encoder rerank** of top-30 candidates — the standard fix
   once a bi-encoder plateaus, but it costs a new local model and
   ~100–300 ms/query; last resort, not first.

**State at close (2026-12-09):** katha story store rebuilt (1,226
sections / 58 files, `--check` clean); apparatus 16,374 rows, granite
NULL = 0; live-store eval reproduces the backup numbers exactly.

## 8. Implementation pass (2026-12-09): lexical fusion landed, whitening measured and rejected for serving

Operator go-ahead: "implement the search improvs" (m02385). The pass
landed the fusion + lexical fixes, built the whitening infrastructure,
and measured both decisions below. Cross-encoder rerank remains
unbuilt (no local reranker model on the box; still last resort).

**Landed in `helpers/master_query.py` apparatus leg** (was cosine-only):
cosine (max over alias-variant granite vectors, stacked numpy) fused
via RRF (k=60, lexical weight 2.0 = `--wlex` serving default) with a
lexical leg over title+text. Two lexical fixes were forced by the
first smoke, which ranked Sabha 91/92 at 4–5 behind Adi junk:
**folding** (NFD-strip via regex sub, `_fold_fast`, ~0.4 s corpus-wide;
ascii `draupadi` now matches `draupadī`) and **idf weighting**
(`log((N+1)/(df+1))+1` per term; stopwords no longer tie every row).
Dedup by (parva, adhyaya) kept; the displayed tag is taken from the
chapter row of the passage when one exists (title beats "Spread 10"),
snippet text stays the best-matching row's own. Exact (`--exact`) path
unchanged apart from the same dedup/parva-name fixes.

**Measured (41 anchors, live store, `eval_golden.py --apparatus`):**

| config | strict MRR@10 | adhyaya±1 MRR@10 |
|---|---|---|
| cosine + dedup | 0.038 | 0.293 |
| lexical (folded+idf) alone + dedup | 0.220 | 0.462 |
| **RRF fusion + dedup (serving)** | **0.167** | **0.565** (37/41; hit@1 18/41, hit@3 27/41) |
| RRF + prefer-chapter representative | 0.339 | 0.565 (identical ±1) |

Prefer-chapter swaps only the representative row at the same rank, so
±1 is identical by construction and the strict gain is an
anchor-distribution artifact (31/41 anchors are chapter rows) bought
by showing the chapter intro instead of the passage-specific row that
matched. NOT adopted: serving keeps the best-matching row's text with
the chapter row's title as tag — same passage retrieval, more
informative snippet.

**Whitening: built, measured, rejected for serving.**
`helpers/whiten_apparatus.py --apply` fitted PCA whitening (383/384
dims kept, eigen floor 1e-6·max) into `embedding_white FLOAT[383]` +
`Parvas/apparatus_whitening.npz` (backup first:
`Parvas/db-backup/katha_backup.pre-whiten.db`); stored-white eval
reproduces the on-the-fly numbers exactly (0.091 / 0.344).
`apparatus_fresh.py` carries `embedding_white` by natural key on
per-parva replace (verified on a scratch DB copy: 2,689/2,689 Sabha
rows carried, other parvas untouched). But whitening **loses where it
matters**: under RRF fusion 0.393 vs 0.416 (old lexical), and on a
12-query named A/B (the real query distribution) MRR@10 0.421 vs raw
0.546 — "Draupadi disrobing", "Yaksha questions", "Astika stops the
snake sacrifice" passages vanish entirely, and the sana context block
returns unrelated commentary for "Uttanka earrings". It only lifts
name-free paraphrase in cosine-only mode (0.289 → 0.344), a regime
serving no longer uses. Decision: **no serving leg reads the white
column** (`master_query` fused leg and `sana_query` cosine context
both stay raw granite); the column/npz/script remain as experiment
infrastructure. Revisit only if a cosine-only paraphrase surface
appears.

**Verified:** Draupadi smoke now tops with Sabha 89 chapter tag +
matched spread text (was Adi junk under v1 lexical); sana context for
"Uttanka earrings" back to correct spread 3.105; exact path smoke OK;
all touched modules compile; total master apparatus query ~2.6 s
(fold + lexical scan over 16,374 rows is the cost — accepted).

