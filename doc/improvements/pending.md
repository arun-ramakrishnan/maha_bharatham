# Pending improvements

Open items with their revisit triggers; executed work is recorded in
`completed.md` and, when a proposal existed, in `archive/<area>/`.

- **Story-quality slices — katha leg deliberately stale (2026-12-19)**:
  proposal `story_quality_checks_2026_12_19.md` is archived; S1–S5
  (blockquote drift, static checks 5–6, citation checker, judge ledger,
  Makefile/doc wiring) are complete. S6 closeout validations were run
  except `katha-check`: `katha_fresh.py --check` reports new=101,
  gone=101, changed=164. Operator chose (2026-12-19) to leave the katha
  index stale rather than run `katha_fresh --update`, so `make validate`
  and `make maint-check` still stop at `katha-check`. Revisit when the
  operator asks for a katha refresh or the index must be query-fresh.
  Judge verdicts are bound in
  `doc/improvements/bulkjudge_sabha_20261219.json` (242 PASS).
- **Sabha Parva story renders — parse layer complete (2026-12-16)**:
  the store has parva 2 fully ingested — 4,383 verses across 103
  adhyāyas, Sanskrit attached 4,383/4,383 (16 OCR stragglers fixed
  today: 13 chunk re-OCRs at 400 DPI plus 9 danda-digit repairs under
  verse-sequence logic, manifest at
  `Parvas/Sabha_Parva/ocr_sanskrit/_danda_repair_20261216.json`),
  embeddings 4,383/4,383, golden eval MRR@10 0.692 (27/30 exact,
  `Parvas/Sabha_Parva/golden_queries.json`), end-to-end check green
  (sana_fresh, exact 2.1.1, semantic query). Story layer pilot done (2026-12-16):
  Mantraparva 2.1.1–2.2.40 rendered (4 files, 72 verses, story-qa green,
  katha 9430 sections, store repairs manifest
  `Parvas/Sabha_Parva/ocr_sanskrit/_store_repairs_20261216.json`, 9 fixes;
  resonance sections deferred to the embedding pass). Remaining: the rest
  of the story layer — see `Parvas/Sabha_Parva/stories/COVERAGE.md` (⏳
  ranges 2.2.41 … 2.103.*); render + judge + story_nav per
  `doc/procedures/story_render.md`, then keeper lanes at scale.
  **katha refresh/apply PARKED until the end of the Sabha render arc**
  (user 2026-12-16): no `katha_fresh` runs mid-arc; a single refresh at
  close-out, after story_nav. OCR note: indra-ocr cannot install
  on CPython 3.15 (no onnxruntime wheel) — OCR runs use the throwaway
  3.14 venv at `/mnt/data/tmp/opencode/venv-ocr314`; tracked as
  `doc/improvements/proposals/ocr_python315_onnxruntime_2026_12_16.md`
  (unblock: onnxruntime cp315 wheels, upstream #33271 / PR #33359).
- **Digvijaya arc 2.26–2.35 — review recorded (2026-12-17)**: all 23
  story files reviewed against §8.1/§8.1a by read-only reviewer
  sessions, findings fixed and each file re-checked after its fixes;
  final verdicts 22 PASS, 1 PASS-WITH-MINOR (a doubt on a count only),
  0 FAIL; 277 fix edits; gate PASS 23/23, grammar mismatch 0, coverage
  ≥ 97.8%. Judge entries with each file's sha256 at verdict time:
  `doc/improvements/review_digvijaya_20261217.json` (a verdict holds
  only while the hash matches the file on disk). Open after the review:
  (a) RESOLVED 2026-12-17: the 293 echoing per-verse “What happens”
  lines were rewritten (echo check ratio > 0.9 now 0 of 319 across the
  17 files); Pipeline notes carry the rewrite note instead of the gap
  disclosure (trigger: user ruling on a rewrite);
  (b) RESOLVED 2026-12-17: 2.32.11 वीराश्विनेयः read as Sahadeva (the verse
  sits inside Sahadeva's southern digvijaya in the Vulgate and the CE —
  2.32.11 maps to CE 2.28.10 — and its context is the Narmadā/Māhiṣmatī
  route); the four resonance bullets name Sahadeva;
  (c) RESOLVED 2026-12-17: checked against the printed CE (GRETIL
  BORI CE, Tokunaga/Smith) — CE 2.28.11 is K 2.32.23 verbatim;
  K 2.33.21 = CE appended units 2.28.53b@015_0056–0057; apparatus
  tag corrected, both Recension notes state the verified mapping;
  independently re-verified same day against GRETIL mbh_02_u.htm
  (Smith revision): CE 2.28.11 "tato ratnāny upādāya purīṃ māhiṣmatīṃ
  yayau / tatra nīlena rājñā sa cakre yuddhaṃ nararṣabhaḥ" = K 2.32.23
  verbatim, and units @015_0056–0057 "dūtena tarasā coḷaṃ vijitya
  dramiḷeśvaram / tato ratnāny upādāya pāṇḍyasya viṣayaṃ yayau" =
  K 2.33.21 (only spelling variant dramiḷa vs Kumbhakonam द्रमिड) —
  the shared formula "tato ratnāny upādāya … yayau" is what fooled the
  original apparatus tag; (d) RESOLVED 2026-12-17: story_nav.py rewritten — scans every Parvas/*/stories (not just Adi), --check validates chain LINK content (prev/next label+target, center range, thread), --apply --force regenerates canonical chains; corpus normalized: 751 chain lines rewritten, recheck 0 missing / 0 wrong;
  (e) RESOLVED 2026-12-17: grammar triage done — 1 file-label fix (jarasandhavadhaparva_2_21_1-20 v.5 औशीनर्याम् acc.→loc. sg. f., agreeing with शूद्रायाम् in the same row and the begot-upon idiom) and 5 recorded parser limitations in Parvas/database/grammar_audit_limitations.json (now 213 entries): स्वयम्भुवः (2_11), गता (2_14_77), काक्षीवतः + अगमन् (2_17), भूरिणि (2_25_74). All five files re-gated: PASS, mismatch=0, coverage ≥ 96.8%. Edits made after the user's
  last stack refresh are uncommitted in the worktree (at the time of
  writing: the Review record paragraphs in all 23 files and the last
  few fixes), so the stgit stack needs one more refresh; the katha
  index reports these 23 files as changed until the parked refresh
  runs.
- **Digvijaya arc — bulk judge pass complete (2026-12-17)**: 23/23 PASS
  (2.26.1-13 … 2.35.1-20), verdicts + sha256-at-verdict in
  `doc/improvements/bulkjudge_digvijaya_20261217.json`. Two files failed
  first pass, fixed, re-judged to PASS: 2_32_1-20 (invented king
  "Karada", missing character grouping, broken 2.32.19 fragment) and
  2_29_21-40 (three prose inventions: "Seven-Limbed Peaks",
  "Keturāla" ×17 → Ketumāla, invented river direction). No verse-level
  errors found. bulk_judge.py fixed: evidence fetch hardcoded parva=1,
  now derives parva from the file's directory.
- RESOLVED 2026-12-19 (gloss+dup cleanup): 3.215.1–5 held duplicated 3.211 text — the p.3468 heading `२१५` is a १↔५ misread of २११. True 3.215.1–5 restored from OCR p.3532; Vana dup_groups back to 0. See doc/improvements/store_gloss_dup_repair_20261219.json.
- Vana English saturation remainder: 10,372 rows with len(english)>=120 are still strict first-line prefixes of the pdf_pipeline md full translation (S2 repaired only the 934 rows under 120 chars per operator scope, 2026-12-19). Batch re-ingest + re-embed when scheduled; see doc/improvements/store_english_repair_20261219.json.
- Store-quality S4 (Vana shloka_chunks) DEFERRED by operator 2026-12-19 (fresh arc later); S6 final archive waits on it. store_check warns on parva-3 chunk coverage meanwhile.
