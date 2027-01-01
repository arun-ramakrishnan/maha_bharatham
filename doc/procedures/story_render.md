# Procedure: Rendering a Shloka Range in the Detailed Story Style

**Status:** live · **Owner:** agent sessions · **Last verified:** 2026-12-07

This procedure lets any session take a parva + shloka range and produce the
detailed, chapter-spanning story render this project uses for its Mahābhārata
discussions (see `Parvas/Adi_Parva/stories/*.md` for exemplars).

---

## 1. Inputs

- **Parva number** (`--parva N`; 1 = Adi, 2 = Sabha, … per
  `helpers/parva_io.py` `PARVA_MAP`)
- **Range** like `1.5.21-30` (adhyāya.verse–verse) or `1.4.11-1.5.10`
  (cross-chapter). The user may say "next 10" — derive from the last
  rendered range (covered below).

## 2. Environment

- Repo: `/home/arun/Research/sanathanam` (git, stgit-managed; DO NOT commit
  or push unless explicitly asked)
- Python: `.venv/bin/python3` (local venv; deps already installed)
- Corpus DB per parva: `Parvas/<Name>_Parva/<short>.duckdb`
  (e.g. `Parvas/Adi_Parva/adi.duckdb`)
- Embedding server: `helpers/llama_servers.sh status bge` (bge-m3 Q8_0 on
  :8734) — start with `make bge-server` if down
- Pipeline Makefile targets are PARVA-aware: `make query/exact/normalize/
  attach/embed/eval PARVA=N`

## 3. Locate the data (EXACT steps)

### 3.1 Check what exists in the DB for the range

```bash
cd /home/arun/Research/sanathanam
.venv/bin/python3 - <<'EOF'
import sys; sys.path.insert(0,'helpers')
import duckdb
db=duckdb.connect("Parvas/<Name>_Parva/<short>.duckdb", read_only=True)
# adhyaya A, verses a..b
rows=db.execute("""
  SELECT adhyaya, verse, verse_end, english, sanskrit, bori_ce, page
  FROM verses WHERE adhyaya=? AND verse BETWEEN ? AND ? ORDER BY verse
  """, [A, a, b]).fetchall()
for r in rows: print(r)
db.close()
EOF
```

- If `sanskrit` is NULL for many rows: the attach step didn't cover them
  (OCR marker loss). See §4.
- If `sanskrit` of consecutive verses is **identical** (duplication
  artifact): the OCR verse markers were lost on that page, and the attach
  glued one verse's text onto neighbors. **Do not trust it** — re-extract
  from the raw OCR page (§4.2).

### 3.2 Find the md (English + apparatus) source

The parsed md per parva:
`Parvas/<Name>_Parva/pdf_pipeline/Adhyayas_*_*.md`

Find the exact line numbers of the English verses:

```bash
grep -n "1.5.21\]\|1.5.22\]" Parvas/Adi_Parva/pdf_pipeline/Adhyayas_1_260.md
```

Read the **full spread** from the first to the last verse line (about ±40
lines): this contains the complete English translation, the
editorial "Spread" summaries, the BORI CE collation tables, and the
variants. These apparatus notes are what make the analysis "detailed".

> **Correction (2026-12-07):** the earlier claim that the DB `english`
> column "is the same text but may be truncated in display" was wrong —
> ingestion had sliced each verse's translation to its FIRST PRINTED LINE
> (~125 chars; 10,830/10,961 Adi rows < 200 chars). Repaired via
> `helpers/fix_english_reslice.py` (md-join re-slice, 15,344/15,344
> coverage, colophon stripped, no-shorter guard) + full re-embed.
> Renders are unaffected either way: they pull the md spread directly.

### 3.3 Find the Sanskrit

Raw OCR slices (per even/pdf page, Devanāgarī):
`Parvas/Adi_Parva/ocr_sanskrit/even_XXXX-YYYY.txt`

Page→adhyāya seeds: the md has `ADHYĀYA N **p**` headers (English page p;
Sanskrit page = p-1). To find which even page carries a chapter/verse:

```bash
grep -n "ADHYĀYA 6 \*\*" Parvas/Adi_Parva/pdf_pipeline/Adhyayas_1_260.md
# → e.g. "... ADHYĀYA 6 **395**" ⇒ Sanskrit page 394 ( = 395-1)
```

Then extract that page from the OCR slice:

```bash
awk '/PDF page 394/,/PDF page 396/' Parvas/Adi_Parva/ocr_sanskrit/even_0390-0400.txt
```

(Use a slice file containing the page; if not present find the right range
file.) Chapter titles and BORI CE placards are also there.

## 4. Handling gaps / OCR artifacts

### 4.1 Missing Sanskrit
Rerun OCR at higher DPI (300 standard, targeted 400) on the affected even
pages (see `doc/procedures/parva_parse.md` §OCR DPI), then
`make attach PARVA=N`. Or fix rows individually from the raw OCR page text.

### 4.2 Duplicate Sanskrit (marker loss)
- Identify: SELECT — compare `sanskrit` of adjacent verses.
- Fix: pull the real text from the raw OCR page (§3.3) and UPDATE the row:

```bash
.venv/bin/python3 - <<'EOF'
import sys; sys.path.insert(0,'helpers')
import duckdb
db=duckdb.connect("Parvas/Adi_Parva/adi.duckdb")
db.execute("UPDATE verses SET sanskrit=? WHERE adhyaya=? AND verse=?",
           ["<devanagari text>", A, v])
db.close()
EOF
```

## 5. Embedding retrieval (for analysis + cross-references)

Embeddings are used to *enrich the analysis* (thematic links, echoes
elsewhere in the epic), not as the source of verse text. Two lenses now
exist: `sana` (source verses) and `katha` (our own story renders), with
the federated `master_query` as the single front door.

```bash
# semantic top-k on source verses (default parva=1)
.venv/bin/python3 helpers/sana_query.py "agney rasa, curse, truth vs falsehood" --parva 1 --topk 5
# exact typed-key lookup
.venv/bin/python3 helpers/sana_query.py --exact 1.6.12 --parva 1
# semantic top-k on our rendered stories (katha index must be fresh)
.venv/bin/python3 helpers/katha_query.py "Agni's curse pays off" --topk 5
# same search scoped to one upaparva / one adhyaya / one story file
.venv/bin/python3 helpers/katha_query.py "Draupadī" --upaparva svayamvara --topk 5
.venv/bin/python3 helpers/katha_query.py --list --adhyaya 202
.venv/bin/python3 helpers/katha_query.py "Draupadī" --file svayamvara_1_202_41-41
# federated: all legs at once
.venv/bin/python3 helpers/master_query.py "Agni's curse pays off"
# composite freshness gate: exit 0 if every leg is fresh
.venv/bin/python3 helpers/fresh.py --check
```

- Cross-reference hits that matter (e.g. the later payoff of a promise,
  the same lineage elsewhere) are quoted inside the Analysis/Story Analysis.
- The user may ask for "skip the embedding cross ref display" — then use
  embeddings only for the analysis body, don't print a table.

## 6. Output format

Produce a markdown file and — per user preference — also render inline in
chat. File target: `Parvas/<Name>_Parva/stories/<upaparva>_<range>.md`
(e.g. `Parvas/Adi_Parva/stories/pauloma_1_5_21-30.md`).

### Structure (from the exemplars)

1. **Title + header block**: source edition (Kumbhakonam/Southern recension),
   Adhyāya number & upaparva name, verse range, Sanskrit source (OCR page
   numbers), BORI CE mapping line.
2. **Per-verse sections** (one per verse, in order):
   - Heading: `## 1.5.21 — short epithet`
   - **Devanāgarī blockquote** (the full shloka, Devanāgarī only — never
     romanized/transliterated, per user rule)
   - **Translation** (full English, from the md, never truncated)
   - **Plain-language "What happens"** — 1–2 sentences telling the literal
     action in simple words, before any analysis. This anchors the reader.
   - **Word-by-word unpacking** — the key Sanskrit terms, each glossed
     inline (e.g. *hṛcchaya* = "heart-born desire", a name of Kāma;
     *vicetāḥ* = "bereft of reason"). Show how compounds break down and
     what they *mean* rather than just transliterate.
   - **Imagery, sound & craft** — similes, metaphors, alliteration, the
     meter's feel, how the verse is built (suspension across breaks,
     participles, echoed words). Make the poetry visible.
   - **The human moment** — the emotional/psychological layer: what the
     characters feel, why it matters, the stakes.
   - **Significance** — what this means for the story/epic, with
     recension/apparatus notes where relevant.
3. **Storyline** (right after the header, before the first verse): a
   continuous prose thread that connects the scenes — what led here, what
   happens in this block, what comes next. The blocks read like play
   cut-scenes; the storyline restores the connective tissue between them
   (refer to neighbor parvas in brackets, e.g. [Pauṣyaparva]).
4. **Story Analysis** at the end — *combined format* (locked by user
   2026-12-07):
   - Open with continuous narrative prose — 2–4 substantial paragraphs —
     that RETELS the block as a flowing story: what happens, what the
     characters feel and intend, the tensions, the ironies, the stakes,
     all woven into the narrative line.
   - THEN restore the structured sections (mandatory, alongside prose):
     * **The arc, scene by scene** — numbered scenes with verse ranges
       and a one-line beat each.
     * **Character studies** — each named character, one focused para.
     * **Themes** — bullet list of thematic strands with verse refs.
     * **What comes next** — the hook, forward-pointing.
   - Short labeled notes follow after: **Recension note** + **Embedding-
     confirmed resonances** (each compact, with verse refs).
   - Both halves are mandatory: prose carries the story; sections carry
     scannable analysis. Never drop one for the other.
4. **Pipeline note**: any OCR fixes applied, BORI CE mapping notes.

### Hard rules (user-set)
- Native Sanskrit terms only (purohita, upādhyāya, ṛṣi, brāhmaṇa, yajña,
  satra …) — never English calques like "chaplain".
- Devanāgarī-only quotes (no IAST).
- Full-shloka blockquotes (never key-word snippets).
- Information in the render must trace to the md/OCR/DB; embeddings are
  only for echo/linkage, never as a source of claims.
- Every Sanskrit term that appears in the analysis gets a gloss the first
  time — never assume the reader knows it.
- Headers and bold lead-ins carry the structure; prose stays readable aloud
  (short sentences, no pile-up of parentheticals).
- Each per-verse heading carries the parva name in brackets, e.g.
  `## 1.5.11 — The portrait of the ideal sage [Paulomaparva]` — so the
  reader never loses which parva they are in.
- Name the output file to the ACTUAL rendered range, not the requested
  range, when they differ (e.g. user asked "1.6.11–20" but ch.6 has only
  14 verses → file `pauloma_1_6_1-14.md`, merged over 1.6.1–14). Say so
  explicitly in the reply and in the Recension note.
- Before rendering, check the DB for concatenated/garbled Sanskrit in the
  range (same `sk_len` across consecutive rows = marker-loss dup; garbled
  markers like ॥५३॥ for 13). If found, fix via `UPDATE` with the raw OCR
  page as ground truth FIRST, then render — and record the fix in the
  Pipeline note as done on the render date.
- Embedding resonances: retrieve for the block (e.g. via
  `helpers/sana_query.py` for source verses, or `helpers/katha_query.py` /
  `helpers/master_query.py` when the hit is one of our own story renders),
  keep the relevant hits (self-hit, payoff, consequence/echo), drop thin
  ones; cite with sim values. The katha index must be fresh first
  (`make katha-check`; rebuild via `make katha-fresh`).

## 7. "Next 10" workflow

- Track the last rendered range (name of the last story file).
- Query the DB for the max verse of the current adhyāya; if the chapter
  ends before the requested range (`SELECT MAX(verse) FROM verses WHERE
  adhyaya=?`), either stop at the chapter end or bridge into the next
  adhyāya as a natural story unit and say so explicitly (e.g. "1.5.31–36"
  because ch.5 has 36 verses).
- Don't silently cross into a new chapter: call it out in the title.

## 8. Checklist before finishing
- [ ] Every verse in the range has a Devanāgarī blockquote from the raw OCR
      page (not DB copies that show duplication).
- [ ] English translation comes from the md spread (full), not truncated DB
      display.
- [ ] BORI CE mapping / KM-only † markers noted where present.
- [ ] Story Analysis synthesizes the whole set, not verse-by-verse echo.
- [ ] `make story-check` passes on the new file (structural + quality floors,
      see §8.1) — run it BEFORE flipping COVERAGE to ✅.
- [ ] File saved under `stories/`; if the user asked for it, also rendered
      in chat.
- [ ] If this render introduced a new upaparva slug: added it to
      `UPAPARVA_REGISTRY`, regenerated the `upaparva_names` roster and
      concept notes (`make okf-concepts APPLY=1`), and `make ontology-check`
      passes.
- [ ] No commits/pushes (user owns stgit).

**Validation targets (2026-12-19).** `make validate` runs the per-file
`story-check --changed`, katha drift, `story-qa`, `story-citation-check`,
and `judge-check`. `story-qa` stays dirty-scoped by default; `FULL=1`
forces the full static spot-audit and raw md-lint. Citation and judge
checks are read-only: citation errors block, warnings are advisory; judge
freshness fails on any story edit without a newer verdict entry. `make
maint-check` adds `store-qa` (store invariants) and `judge-check` to the
katha/db checks. See `doc/okf/validation_layer.md` §S4 for flags and ledger
regeneration.

### 8.1 Inline judging (mechanical gate + self-review rubric)

The render is judged twice, inline, before it is marked done:

1. **Mechanical gate (deterministic, blocking).** Right after writing the
   file run:

   ```bash
   .venv/bin/python3 helpers/story_check.py Parvas/<X>_Parva/stories/<file>.md
   ```

   (or `make story-check PARVA=N` for the whole parva; `RANGE=1.41.1-20`
   narrows to a verse range, `CHANGED=1` to files dirty vs HEAD). It
   enforces the
   locked template AND the quality floors (retelling ≥ 60 prose words,
   arc ≥ 2 beats, characters ≥ 2, themes ≥ 2, per-verse fields at verse
   count). A FAIL means the render is not done: fix and re-run. Do not flip
   COVERAGE or build a Chain link on a failing file.

   **Grammar audit + coverage gate (2026-12-14, extended 2026-12-15):**
   add `--grammar` to the same command (`story_check.py --grammar <file>`,
   or `--parva N --grammar`). It runs `helpers/audit_grammar.py` over the
   `**Word-by-word:**` lines with `sanskrit_parser` and prints, per file,
   `GRAMMAR <file> scored=… agree=… limitation=… mismatch=… lacuna=…
   no_parse=… coverage=…% of-parsed=…%`, a `COVERAGE` line, and one
   `MISMATCH <token> | <label> | <reason>` line per unexplained conflict.
   Verdicts: `agree`; `limitation` = recorded parser dictionary/paradigm/
   analyzer gap (gender variant, numeral inflection, homograph stem), kept
   in `Parvas/database/grammar_audit_limitations.json` (keyed by
   token+parsed-label signature) — NOT a label error; `mismatch` = same
   family parsed but unexplained → label-error candidate (re-check the
   label against the printed Devanāgarī and parser analysis, fix the label
   when wrong, or add a verified limitation entry); `lacuna` (parser knows
   the form only in another POS family) and `no_parse` (dictionary gap,
   unresolved compound, OCR form) are not defects; `skipped` = token has
   no parseable grammar tag (bare `word (sense)`, no-Sanskrit note …).
   **Coverage gate:** `coverage = tagged / (tagged + skipped)`; default
   floor 90% (`--grammar-min-coverage PCT`). Any file below the floor
   prints `LOW-COVERAGE` and makes `--grammar` exit 1 (pass
   `--grammar-advisory` to keep the old advisory-only behaviour). Structural
   PASS/FAIL is unchanged; agreement findings never change the exit code.
   Triage record: `helpers/audit_triage.py` writes
   `Parvas/database/grammar_audit_triage.json` (corpus totals, low-coverage
   files, limitation summary, legacy weak-render slice, pending label
   edits). Mandatory review threshold: `of-parsed` agreement < 90%.

2. **Self-review rubric (judgment, blocking on any "no").** The rendering
   agent re-reads its own output against this list and either fixes the
   file or records the reason in the Pipeline note:
   - Retelling fidelity: every claim in the Story Analysis traces to the
     md/OCR/DB of this range; no invented characters, events, or numbers.
   - Synthesis, not echo: the retelling argues about the block as a whole;
     it is not a paraphrase of the per-verse sections.
   - Arc completeness: every scene beat in the Storyline appears in the arc
     list, with verse ranges.
   - Character coverage: every named character of the block appears in the
     character studies (or a reason is given for grouping).
   - Theme evidence: each theme cites at least one verse.
   - What-comes-next: points to a real next range (COVERAGE order) or says
     the chapter/parva ends.
   - Verbatim discipline: Devanāgarī blockquotes match the store cell
     exactly; any repair is listed in the Pipeline note.

   When a separate reviewing agent is used (subagent pass), it runs this
   same rubric against the file and returns PASS / findings; the findings
   are applied before COVERAGE is flipped.

Only after 1 and 2 pass: flip COVERAGE to ✅, then `story_nav.py --apply`.

### 8.1a Quality exemplars and anti-template rules (canon)

The §8.1 rubric is the standard; these files are its concrete floor. Read the
nearest one BEFORE rendering, and add a file to the list (in the same commit
that lands it) whenever it clears the bar.

- **Structure exemplar:** `Parvas/Adi_Parva/stories/sambhava_1_150_1-20.md` —
  the locked block set (H1 + chain, header, Storyline, per-verse sections,
  combined Story Analysis, `###` Recension/Pipeline notes).
- **Quality exemplars (2026-12-14, inline trial, story_check PASS):**
  `svayamvara_1_202_41-41.md`, `khandavadaha_1_250_21-21.md`,
  `khandavadaha_1_252_21-22.md`, `khandavadaha_1_256_21-23.md`,
  `arjunavanavasa_1_248_41-45.md`, `arjunavanavasa_1_247_81-85.md`.

Anti-template rules (each one earned by a failed judge round; none optional):

1. **Word-by-word is a lexical gloss, never an alignment.** Gloss each
   Sanskrit word on its own (dictionary sense + grammatical form), splitting
   compounds into real parts. Pairing Sanskrit words positionally with the
   English translation is forbidden. Debris is forbidden ("in comp. for …",
   "aspirate of …", "mfn", "°", stray homonym senses like a Jain goddess or
   a cardamom for a battle word).
2. **Uncertainty policy:** `(uncertain)` is allowed only for genuinely
   unknown forms; OCR-corrupt forms are reconstructed transparently
   ("printed X, read Y"). A high uncertain rate is a fail, and so is a gloss
   that is confidently wrong. **Worst case for OCR damage:** if a form is
   too damaged to parse into words, gloss the intact phrase as a whole
   (roman-IAST transliteration + running sense is acceptable there) and
   mark it — never invent Devanāgarī and never leave the line empty.
   **Corpus rule (2026-12-14):** the Word-by-word field MUST use the
   per-word Devanāgarī `·` style — one entry per Sanskrit word, separated
   by `·`, each with sense + grammatical form. The roman-IAST
   phrase-segment style (`*token* — "sense"; …`, whole-line paraphrase) is
   RETIRED: it predates this doctrine and was grandfathered until
   2026-12-14, when the operator ordered the ~60 legacy files
   (anukramanika 15, astika 23, pauloma 13, caitraratha 6, sambhava 5,
   plus the 2 mixed sambhava files) rewritten to the `·` standard. All
   renders from now on — Ādiparva fixes and Sabha Parva onward — must use
   the `·` style from file one.
3. **No repeated sentence frames.** What happens / Imagery / Human moment /
   Significance are written from each verse's own content; a frame reused
   across verses or files (e.g. "the weight falls on …", "the speaker's
   composure is the drama") fails the file.
4. **Characters are people, and only present ones.** Never entries like
   "Then", "Having", "Those"; each named figure gets the role/action it has
   in this block, not "plays a part".
5. **Themes carry evidence:** a specific title, a verse citation, and the
   actual quoted evidence (never "gives the evidence", never range-only).
6. **Arc beats are scenes:** who, where, what changes; at least 2 beats
   (story_check floor); never 5-verse chunks with truncated opening quotes.
7. **H1 is a title**, complete, never an opening fragment cut mid-phrase.
8. **What Comes Next** points only at what these verses actually set up.
9. **Pipeline notes stay honest:** never write a judge or resonance line that
   did not happen; the census line and dated stamp are mandatory, the rest
   only if true.
10. **Judge provenance:** every judge entry records the file's sha256 at
    verdict time (`{"file":…,"sha256":…,"verdict":…,"findings":[…]}`). A
    verdict is trusted only while that hash matches the file on disk; a file
    rewritten after judging is un-judged. Kill detached renderer processes
    before judging, so no verdict scores a moving target.

### 8.2 Bulk rubric pass (out-of-loop, on request only)

Operator ruling (2026-12-12): the bulk judge is expensive at story
granularity and is NOT part of the main render loop. The hot path is
§8.1 (mechanical gate + self-review); the bulk judge is a separate
phase the operator asks for, never a step of a render.

- **Trigger:** operator says "bulk judge" (or an arc ends and the
  operator wants an independent pass). Never automatic, never a
  silent skip.
- **Mechanical half:** `make story-check PARVA=N` over every render of the
  parva (the script gate is cheap, always run it). Add `--grammar` to run
  the per-word grammar audit + coverage gate (§8.1) and hand its per-file
  `GRAMMAR`/`COVERAGE`/`MISMATCH` lines to the reviewer as evidence
  (`LOW-COVERAGE` files fail this half unless `--grammar-advisory`).
- **Grammar limitations front-loaded (proposal
  `doc/improvements/archive/stories/render_lane_throughput_2026_12_22.md` S3):** record known parser-gap keys in
  `Parvas/database/grammar_audit_limitations.json` BEFORE the arc, then run
  `story_check.py <file> --grammar --no-cache` exactly once per file. The
  grammar report is cached by file SHA
  (`Parvas/database/grammar_audit_cache.json`), so any later limitations
  change requires `--no-cache`; inline triage loops are the expensive path.
- **Model-agnostic:** this procedure pins no model. Delegated
  lanes/reviewers run on whatever model the operator has selected at
  launch time; to change model, end the old sessions and launch fresh
  ones (a resumed session keeps its launch model).
- **Judgment half (default):** at most **2 concurrent reviewer
  subagents**, each fed files **in batches** (small groups, not one
  session per file), running the §8.1 rubric; collect PASS / findings;
  apply findings; fix any file that fails, then re-run
  `story_nav --apply`. **One judge round only (operator ruling
  2026-12-23, token-budget cap):** no round-2 re-judge of fixed files.
  The host gates each fixed file (`story_check --grammar --no-cache`,
  mismatch 0), records the dated `Bulk-judge fix` note in the file,
  and binds the PASS verdict to the final sha256 with the fix-note
  trail disclosed in the ledger's `hash_basis`/`tool_fix`. Re-judging
  is only allowed on explicit operator approval. The
  `helpers/bulk_judge.py --workers` CLI route is opt-in only (operator
  asks, or harness subagents unavailable); when used, cap `--workers 2`
  likewise.
- **STRICT — sessions stay alive (operator ruling 2026-12-13,
  generalized same day):** the same (max 2) subagent sessions are kept
  alive across ALL batches and fix passes — for reviewer/judge work
  AND for render delegation alike. The **same set** of (max 2) sessions
  serves both phases: render lanes and judge lanes are the same
  subagents; never maintain separate render and judge pools (operator
  ruling 2026-12-22). Continue them via follow-up
  (sessionID); never spawn a fresh subagent per batch or per file,
  and never run more than 2 live delegated sessions at once. A new
  session re-pays its full context (rubric/format, orientation, prior
  findings) in tokens; per-batch spawns are prohibited. A replacement
  session starts only after a predecessor has ended.
  **Operator override (2026-12-23):** for bulk-judge passes only, the
  operator may explicitly request 2 *additional* concurrent lanes (4
  total) on disjoint file slices. Do not retire existing idle sessions
  to make room for the additional pair; launch the additional pair
  alongside them without interrupting anyone.
- **STRICT — no lane fan-out (operator ruling 2026-12-22, m08628):** the
  max-2 cap counts **all** live delegated sessions, including any child
  subagents a lane spawns. A render lane processes its assigned prompt
  list **sequentially inside its own session**; it must never create
  workers/children, whatever model they run on. The host
  launches at most two lanes and adds no further subagents while they run.
  If a lane does fan out, interrupt its children immediately, then continue
  the lane via follow-up (sessionID) after re-running gates on any files
  the interrupted children already wrote. On 2026-12-22 a batch briefly ran
  two lanes plus six children (8 sessions) before the host interrupted the
  children — this is the failure this rule prevents.
- **Record:** the batch's findings go into the affected files' Pipeline
  notes (or a single dated `bulk_judge` note per file), so the extra
  pass leaves the same trail as the inline one.
- **Host-side staging and closeout (S1/S5):** before lanes, run
  `render_extract.py --parva P --adhyaya A --lo L --hi H --outdir DIR` per
  file and finish OCR/store repairs on the host; lanes get self-contained
  extracts and never touch OCR, stores, COVERAGE.md or nav. After the
  lanes, run the gates once on the host: `make render-closeout PARVA=N`
  (story-check `--grammar --no-cache`, render_resync apply + audit,
  story_nav apply + check, judge ledger check).
- **COVERAGE:** flipping is governed by the mechanical gate, not by the
  bulk judge: a file that passes `story_check` is ✅ even if the bulk
  judge has not run on it. A bulk-judge finding is a defect report to
  fix, not a reason a mechanically-passing row stays ⏳.

## 9. Cross-references
- `doc/design/ARCHITECTURE.md` — data model & pipeline
- `doc/design/PROJECT_MAP.md` — scaling plan
- `doc/procedures/parva_parse.md` — ingestion/OCR runbook (DPI standards)
- `helpers/parva_io.py` — path conventions, PARVA_MAP
- `helpers/sana_query.py` — semantic/exact query CLI (source verses)
- `helpers/katha_query.py` / `helpers/katha_fresh.py` — story-render index & search
- `helpers/master_query.py` — federated front door (sana/katha/doc legs)
- `helpers/doc_query.py` — doc leg search (doc/design + doc/procedures)
- `helpers/fresh.py` — composite freshness gate (`make search-fresh`)
- Exemplar story files: `Parvas/Adi_Parva/stories/pauloma_1_6_1-14.md`,
  `.../poushya_1_3_181-185.md`
- Reference render (combined format, current): `Parvas/Adi_Parva/stories/
  pauloma_1_6_1-14.md` — the canonical shape for future blocks
- `doc/improvements/archive/tooling/defect_classes_2026_12_25.md` — defect-class
  registry (D1–D10) for grandfathered & tolerated file defects, with detection
  rules, live census, mechanism, and exit criteria; machine-readable truth lives
  in `helpers/echo_legacy.json`, `grammar_limitations.json`, and judge ledgers

### 9.1 Defect-class pointer table (mirrors D1–D10)

| ID | Class | Status | Gate / mechanism | Machine truth |
|---|---|---|---|---|
| D1 | Echo containment (shortened near-copy What-happens) | CLOSED 2026-12-25 — 887 lines / 300 files repaired, 0 remaining | `story_check.echo_deficits` (CHECK_VERSION 8): containment > 0.9 + ordered LCS > 0.9, ≥8 unique tokens; Jaccard > 0.9; strict corpus-wide, no grandfather | `bulkjudge_d1_echo_repair_20261225.json` |
| D2 | Grammar advisory (`limitation` / `lacuna` / `no_parse`) | ACTIVE by design, no arc | `--grammar`: tag coverage ≥ 90%, only `mismatch` blocks; parser gaps noted in Pipeline Note | `grammar_limitations.json` |
| D3 | Echo Jaccard grandfather, Adi 1–51 | CLOSED 2026-12-18 | Jaccard > 0.9 hard-fails corpus-wide (CHECK_VERSION 6) | — |
| D4 | Roman-IAST Word-by-word style (~62 Adi files) | CLOSED 2026-12-14 | per-word Devanāgarī `·` standard | — |
| D5 | Store/OCR defects quoted verbatim | ACTIVE by design, no story-layer arc | blockquote equals store cell byte-for-byte (`render_resync`), defects glossed/flagged in Recension/Pipeline notes | `_store_repairs` logs |
| D6 | Apparatus orphan prose lines | ACTIVE tolerated warnings (3 Adi verse wraps, 0 real entry losses, Dec-25 audit) | warning only; `make apparatus-check` passes | `doc/improvements/apparatus_orphan_audit_20261225.md` |
| D7 | Deferred resonances placeholder | ACTIVE by design, no arc | `### Embedding-confirmed resonances` → `Deferred to the post-render embedding pass.` | — |
| D8 | Superseded judge-ledger hashes | ACTIVE by design, no arc | `judge_ledger.py --check` binds latest PASS entry per file (369 superseded) | `doc/improvements/bulk_judge/bulkjudge_*.json` |
| D9 | PASS-WITH-MINOR verdicts | ACTIVE tolerated mechanism; current census 0 | PASS-WITH-MINOR counts as PASS for freshness; historical entry resolved 2026-12-25 | `doc/improvements/bulk_judge/review_digvijaya_20261217.json` |
| D10 | Digvijaya What-happens echo disclosure (Dec-17) | CLOSED 2026-12-25; folded into D1 | last containment echo line in `2_29_41-60` repaired, removed from `echo_legacy.json`, re-judged PASS | `bulkjudge_sabha_20261225_d10_echo_fix.json` |

## 10. Chain navigation (post-render step)

Every render carries a `> **Chain:**` line under its H1 linking the
previous and next render in COVERAGE.md order (existing files only —
⏳ pending rows never become dead links), plus the upa-parva thread
label. This is what makes the files readable independently of the
search stack: a reader can walk 1.5.21–36 → 1.6.1–14 → … without the
CLI.

- Generate/regenerate after each render batch:
  `.venv/bin/python3 helpers/story_nav.py --apply` (idempotent; `--force`
  rewrites stale links, e.g. after a new render lands).
- Check coverage: `story_nav.py --check` (exit 1 = some render missing
  the line).
- **Rule 10 — canonical `COVERAGE.md` shape** (encoded 2026-12-29 from
  `Parvas/Udyoga_Parva/stories/COVERAGE.md`; supersedes the older
  `## Adhyay N <Upaparva> — <description> (range)` header note, which does
  not match the current corpus). When creating a new parva's COVERAGE.md,
  copy this exact scaffold — never invent a flat table:

  ```markdown
  # <Name> Parva story-render coverage (<P>.1.1 → <P>.<lastAdhyaya>.last)

  Tracking file for the sequential story backfill (batches of ≤20 ślokas,
  locked combined format). Status: ✅ done · ⏳ pending · ⚠️ needs OCR/DB fix first.

  **Format:** each ✅ file must follow the combined template (prose Story Analysis
  + The arc scene-by-scene / Character studies / Themes / What comes next /
  Recension note / Embedding-confirmed resonances).

  ## Overview

  **<Name>parva — <N> ślokas total (<P>.1.1–<P>.<lastAdhyaya>.<lastVerse>).**

  | Upaparva | Adhyāya | Chapters | Ślokas |
  |----------|---------|----------|--------|
  | <Upaparva display name> | <lo>–<hi> | <chapters> | <ślokas> |

  ## Adhyay 1 <Upaparva display name>
  | Range | Status | File |
  |-------|--------|------|
  | <P>.1.1–20 | ⏳ | <upaparva_slug>_<P>_1_1-20.md |
  ```

  Rules:
  - Section header is exactly `## Adhyay N <Upaparva display name>` —
    no `— <description> (range)` suffix.
  - Every adhyāya gets its own section, in order, with the 3-column
    `| Range | Status | File |` table; one blank line between sections.
  - Rows are ≤20 ślokas, split on adhyāya boundaries (last row ends at
    the chapter's final verse); status is ⏳ until mechanical gate PASS,
    then ✅ (or ⚠️ when OCR/DB repair is needed).
  - Filename stem: `<upaparva_slug>_<P>_<adhyaya>_<lo>-<hi>.md`, using
    the registered `UPAPARVA_REGISTRY` slug and COVERAGE row order for
    Chain links (`story_nav.py`).
  - Registry/concept parity is a closeout gate: whenever a render
    introduces a new `<upaparva_slug>`, add it to
    `helpers/parva_io.py::UPAPARVA_REGISTRY`, regenerate the
    `upaparva_names` roster in `doc/okf/ontology.md`, run
    `make okf-concepts APPLY=1`, and confirm `make ontology-check`
    (wired into `make validate` and `make render-closeout`). Legacy
    prose/diacritic frontmatter strings are normalized through
    `UPAPARVA_LEGACY_ALIASES` / `PARVA_KEY_ALIASES` in `parva_io.py`
    rather than rewriting hashed story files.
- After applying nav lines, re-index the katha leg
  (`helpers/katha_fresh.py --apply`) — the H1 block is a section and
  its text changed.
