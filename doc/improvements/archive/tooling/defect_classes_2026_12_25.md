---
title: "Defect-class registry — grandfathered & tolerated file defects (D1–D10)"
status: executed
filed: "2026-12-25"
area: "doc/procedures/story_render.md, helpers/story_check.py, doc/improvements/bulk_judge/"
outcome: "D1 repaired (887 lines / 300 files); echo_legacy.json removed at CHECK_VERSION 8; D6 audited with 0 entry losses; D10 closed; D2/D5/D7/D8/D9 permanent modes."
---

# Defect-class registry — grandfathered & tolerated file defects

Date: 2026-12-25. Status: executed (registry + exit criteria; D1/D6/D10 arcs closed).
Origin: host inventory requested 2026-12-25 ("what are all the file defect classes
grandfathered till now"), captured verbatim in §Registry. Code changes landed: the
containment echo metric (`helpers/story_check.py` CHECK_VERSION 7, 2026-12-25) and
D1 closure with strict corpus-wide enforcement (CHECK_VERSION 8, 2026-12-25);
everything else below is pre-existing practice made explicit.

## Proposal in one paragraph

Formalize a single defect-class registry (this file, mirrored by a short pointer table
in `doc/procedures/story_render.md`) so every tolerated defect class has: a stable ID,
an exact detection/gate rule, a live census (files/lines), the mechanism that currently
grandfathers/tolerates it, and written exit criteria. No class stays grandfathered
without an exit condition and a named repair arc. Machine-readable subsets that already
exist (`helpers/echo_legacy.json`, `grammar_limitations.json`, judge ledgers) stay the
enforcement truth; this document is the human index into them.

## Registry

### D1. Echo containment (shortened near-copy What-happens) — CLOSED 2026-12-25

- **Detection:** `story_check.echo_deficits` — set containment > 0.9 AND ordered
  (LCS) containment > 0.9, ≥8 unique tokens; Jaccard > 0.9 also fails. Strict
  corpus-wide at `CHECK_VERSION = "8"`.
- **Census at registry creation (2026-12-25 12:30):** 300 files / 887 lines — Adi
  119 files / 399 lines, Sabha 78 / 212, Vana 103 / 276 (0 Jaccard hits).
- **Repair arc (2026-12-25 12:41–13:34):** 31 packets across 3 persistent Ember
  lanes rewrote all 887 flagged `**What happens:**` lines into faithful, plainer
  restatements; only `**What happens:**` lines changed corpus-wide (887 insertions /
  887 deletions). Each batch was verified by `d1_verify.py` (0 remaining deficits),
  `story_check --no-cache` (PASS), and host audits (`d1_audit.py`, `d1_quality.py`).
  `helpers/echo_legacy.json` was regenerated after every wave and deleted at zero;
  the grandfather branch was removed from `helpers/story_check.py` (CHECK_VERSION 8).
  Judge freshness maintained continuously via the supplemental ledger
  `doc/improvements/bulk_judge/bulkjudge_d1_echo_repair_20261225.json` (300 entries).
  Full-corpus `story_check --parva 1/2/3 --no-cache`: 665/242/619 PASS, 0 fail.
- **Exit:** achieved. This arc supersedes the older Digvijaya-only scoping (see D10).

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

### D11. Pre-sim resonance formats counted as filled (Sabha 7 no-sim) — CLOSED 2026-12-26 (gate remains)

- **Was:** Resonance sections written before the sim-curation pass: hand-arrow
  refs (`1.1.16–18 ↔ 1.3.1–10`, Adi 398) and prose close-out notes ("searched,
  weak hits, not promoted", Adi 123; Sabha 7 with no sim bullets at all, plus
  160 in the legacy `(sana sim ...)` label variant). Stub-based censuses
  counted heading presence only, reporting these files as filled ("Sabha: 0
  remaining") — the lacuna surfaced only when a format classifier was run for
  the Adi-fix arc (2026-12-25). Adi's 521 were re-curated to sim format (FIX
  complete 2026-12-25). Correction 2026-12-26: the first classifier draft
  matched only the legacy `(sana sim ...)` label and read Sabha as 167 prose;
  with both labels accepted the true no-sim remainder is 7.
- **Gate (2026-12-26):** `story_check.resonance_format` classifies
  missing|deferred|sim|arrow|prose (single shared classifier); arrow/prose
  FAIL as `RESONANCE_FORMAT:<class>` (CHECK_VERSION 9; canonical bullet
  `(sim 0.xxx)`, legacy `(sana sim 0.xxx)` both count); the explicit Deferred
  stub stays legal. `helpers/resonance_census.py` productizes the census
  (per-parva counts, `--list`, `--strict` exit-1 gate for closeouts).
- **Disposition:** CLOSED 2026-12-26 — Sabha's 7 no-sim files re-curated
  (37 bullets, ledger `bulkjudge_d7_resonance_sabhaFix7_20261226.json`);
  `resonance_census --strict` clean corpus-wide (1526/1526 sim). Gate +
  census remain as permanent operating mode, like the D1 containment gate.

## Appendix: resolved outside the registry

- **CE 2.28.11 double-map (collation copy)** — stories and OCR apparatus were already
  corrected 2026-12-17 (CE 2.28.11 = K 2.32.23; K 2.33.21 = appended units
  2.28.53b@015_0056–0057; see `digvijayaparva_2_32_21-40.md` /
  `digvijayaparva_2_33_21-33.md` Recension notes). Last stale copy — duplicate
  `[BORI CE 2.28.11]` tag in `Parvas/Sabha_Parva/pdf_pipeline/Adhyayas_1_103.md`
  (K2.33.21) — corrected 2026-12-25; review item closed. Not a grandfather class.

## Sequencing

1. D1 repair arc — CLOSED 2026-12-25 (887 lines / 300 files; `echo_legacy.json` and
   grandfather branch removed; CHECK_VERSION 8 strict corpus-wide).
2. D6 — no arc (`doc/improvements/apparatus_orphan_audit_20261225.md`: 0 real entry
   losses; only if a demonstrable entry loss appears in future apparatus audits).
3. D2/D5/D7/D8/D9 are permanent operating modes — no arcs (D9 current census 0).
4. D3/D4 remain closed; registry keeps them so the pattern (grandfather → repair →
   remove) stays precedent for D1.
5. D11 — CLOSED 2026-12-26 (Sabha 7 re-curated; census strict clean).
