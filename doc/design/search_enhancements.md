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
