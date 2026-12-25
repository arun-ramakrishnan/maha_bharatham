# Defect-class registry — grandfathered & tolerated file defects

Date: 2026-12-25. Status: proposal (registry + exit criteria; no repairs in scope here).
Origin: host inventory requested 2026-12-25 ("what are all the file defect classes
grandfathered till now"), captured verbatim in §Registry. The only code change already
landed is the containment echo metric (`helpers/story_check.py` CHECK_VERSION 7,
2026-12-25); everything else below is pre-existing practice made explicit.

## Proposal in one paragraph

Formalize a single defect-class registry (this file, mirrored by a short pointer table
in `doc/procedures/story_render.md`) so every tolerated defect class has: a stable ID,
an exact detection/gate rule, a live census (files/lines), the mechanism that currently
grandfathers/tolerates it, and written exit criteria. No class stays grandfathered
without an exit condition and a named repair arc. Machine-readable subsets that already
exist (`helpers/echo_legacy.json`, `grammar_limitations.json`, judge ledgers) stay the
enforcement truth; this document is the human index into them.

## Registry

### D1. Echo containment (shortened near-copy What-happens) — ACTIVE grandfather

- **Detection:** `story_check.echo_deficits` — set containment > 0.9 AND ordered
  (LCS) containment > 0.9, ≥8 unique tokens. Full-copy class (Jaccard > 0.9) is NOT
  grandfathered and hard-fails everywhere.
- **Census (2026-12-25, tracked files):** 301 files / 888 lines — Adi 119 files,
  Vana 103, Sabha 79 (`helpers/echo_legacy.json`).
- **Mechanism:** containment-only deficits downgraded (skipped) for listed paths only.
- **Exit:** separate echo-repair arc rewrites the flagged What-happens lines in plain
  language; regenerate `echo_legacy.json` after each batch; delete the file (and the
  grandfather branch) when the census reaches zero. This arc supersedes the older
  Digvijaya-only scoping (see D10).

### D2. Grammar advisory tokens (limitation / lacuna / no_parse) — ACTIVE by design

- **Detection:** `story_check --grammar` audit; `limitation` rows are parser-known
  gaps recorded in `grammar_limitations.json`; `lacuna`/`no_parse` are unparsed forms.
- **Gate treatment:** advisory, not failing. A file passes with tag coverage ≥ 90%
  (default floor); only genuine `mismatch` (wrong label vs parser) blocks, and lanes
  must note genuine parser gaps in the Pipeline Note without relabeling correct tags.
- **Exit:** none planned — this is the permanent operating mode, not a backlog.
  The 90% floor is the tolerance; files below it fail.

### D3. Echo Jaccard grandfather, Adi adhyāyas 1–51 — CLOSED

- **Was:** echo gate exempted legacy Adi 1–51 files.
- **Exit (done):** legacy files repaired 2026-12-18; grandfather removed
  (CHECK_VERSION 6). Jaccard > 0.9 has hard-failed corpus-wide ever since.

### D4. Roman-IAST phrase-segment Word-by-word style — CLOSED

- **Was:** ~62 legacy Adi files (anukramanika 15, astika 23, pauloma 13,
  caitraratha 6, sambhava 5, +2 mixed) used whole-line roman-IAST glosses instead of
  the per-word Devanāgarī `·` standard.
- **Exit (done):** grandfathered until 2026-12-14, then rewritten to the `·` standard
  (`doc/procedures/story_render.md` corpus rule).

### D5. Store/OCR defects preserved verbatim in blockquotes — ACTIVE by design

- **Classes:** `missing_sk` (OCR KM-marker loss → STORE-CELL FALLBACK),
  `mismatch_vs_store` (duplicate / header-wrapped / half-line store cells),
  `gloss_mismatch` (EN↔SK drift in the Kumbhakonam baseline), and raw OCR garbles
  inside otherwise sound cells.
- **Gate treatment:** blockquote must equal the store cell byte-for-byte
  (`render_resync` exact-match); defects are quoted verbatim, glossed, and flagged in
  Recension/Pipeline notes. Never silently repaired; never invented.
- **Exit:** none at story layer — fixes belong to the store/OCR layer
  (`_store_repairs` logs). Story files re-sync when the store is repaired.

### D6. Apparatus orphan prose lines — ACTIVE tolerated warnings

- **Detection:** `apparatus_fresh.py` prints `!! orphan prose (no entry header): …`
  (e.g. truncated invocation fragments) while rows/gates still pass.
- **Gate treatment:** warning only; `make apparatus-check` passes (parvas 1–3,
  schema validated). Census grew with the S1 audit
  (`doc/improvements/apparatus_orphan_audit_20261219.md`): most orphans are
  verse-wrap EN lines, a minority matched no entry header.
- **2026-12-25 audit** (`apparatus_orphan_audit_20261225.md`): rows gained from
  the Dec-19 parser fixes (Adi +24, Sabha +5, Vana +421); prose_candidate
  orphans 2,316/898/5,474 → 3/0/0, the 3 remaining (Adi) verified as
  verse-wrap continuations broken by blank lines. No real entry losses remain.
- **Exit:** parser-improvement work only if a real entry loss is demonstrated;
  fragment orphans with no entry home remain tolerated noise.

### D7. Deferred resonances placeholder — ACTIVE by design

- **Form:** `### Embedding-confirmed resonances` → `Deferred to the post-render
  embedding pass.` in every story file (615 Vana files at census time).
- **Gate treatment:** accepted template element (`story_check` SA block requires the
  section; the placeholder satisfies it).
- **Exit:** none at file layer — resonances are enriched by the embedding/katha pass
  outside the story files, not backfilled into them.

### D8. Superseded judge-ledger hashes — ACTIVE by design

- **Mechanism:** `judge_ledger.py --check` binds to the latest PASS entry per file;
  older entries (367 superseded at last census) are retained as history.
  Supersession triggers: nav Chain-link changes, What-comes-next syncs, host
  grammar-label corrections — each recaptured in a supplemental ledger.
- **Exit:** none — this is the versioning mechanism, not a defect backlog.

### D9. PASS-WITH-MINOR verdicts — ACTIVE tolerated (current census: 0)

- **Historical instance (resolved):** `digvijayaparva_2_29_41-60.md` — reviewer
  minor doubts (looser echo count vv.52–54) left as written; recorded
  PASS-WITH-MINOR in `review_digvijaya_20261217.json` and PASS in Sabha ledgers
  (`bulkjudge_sabha_20261218.json`, `…_20261219.json`). On 2026-12-25 its two
  remaining What-happens echo lines (v.54–55 under the containment metric) were
  paraphrased and the file re-judged PASS / `FINDINGS: none` under the legacy
  Sabha rubric (`bulkjudge_sabha_20261225_d10_echo_fix.json`, rounds=2).
- **Current census:** 0 PASS-WITH-MINOR verdicts outstanding across all three
  parvas (1 historical entry in `review_digvijaya_20261217.json`, now closed).
- **Gate treatment:** PASS-WITH-MINOR ledger entries count as PASS for freshness.
- **Exit:** none planned as a class — the mechanism stays available; minors remain
  visible via `fail_history`/findings text if one is ever recorded again.

### D10. Digvijaya What-happens echo disclosure (Dec-17 note) — SUPERSEDED by D1

- **Was:** `review_digvijaya_20261217.json` open item: 292 of 426 What-happens lines
  in 16 files (2.29.61–80 … 2.35.1–20) "repeat the Translation (similarity > 0.9)",
  disclosed in Pipeline notes, awaiting a rewrite decision; the separate arc was
  scoped to these 293 lines.
- **2026-12-25 re-census:** most of the 292 lines were already rewritten in the
  2026-12-17 post-review "What happens" rewrite (recorded in the Pipeline notes
  of the 17 files; Jaccard > 0.9 = 0 at that time). The 2026-12-25 containment
  metric finds exactly 1 remaining line in those 17 files —
  `digvijayaparva_2_29_41-60` pair 14 (containment 0.941, ordered 0.905) —
  repaired 2026-12-25 and removed from `echo_legacy.json`. The original 292-line
  count used a different (unstated) similarity definition. D10 is now CLOSED.
- **Disposition:** fold into D1. The repair arc is scoped by the D1 census
  (301 files / 888 lines), not by the Dec-17 Digvijaya list. The Dec-17 disclosure
  itself remains accurate as a historical note in those Pipeline files.

## Appendix: resolved outside the registry

- **CE 2.28.11 double-map (collation copy)** — stories and OCR apparatus were already
  corrected 2026-12-17 (CE 2.28.11 = K 2.32.23; K 2.33.21 = appended units
  2.28.53b@015_0056–0057; see `digvijayaparva_2_32_21-40.md` /
  `digvijayaparva_2_33_21-33.md` Recension notes). Last stale copy — duplicate
  `[BORI CE 2.28.11]` tag in `Parvas/Sabha_Parva/pdf_pipeline/Adhyayas_1_103.md`
  (K2.33.21) — corrected 2026-12-25; review item closed. Not a grandfather class.

## Sequencing

1. D1 repair arc (888 lines / 301 files) — separate arc, after current render arcs;
   regenerate `echo_legacy.json` per batch; remove grandfather branch at zero.
2. D6 only if a demonstrable entry loss appears in apparatus audits.
3. D2/D5/D7/D8/D9 are permanent operating modes — no arcs (D9 current census 0).
4. D3/D4 remain closed; registry keeps them so the pattern (grandfather → repair →
   remove) stays precedent for D1.
