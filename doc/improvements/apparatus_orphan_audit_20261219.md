# Apparatus orphan-line audit (S1) — 2026-12-19

Method: `helpers/apparatus_fresh.py parse_raw` (now with optional
`orphan_lines` collection: (lineno, text)) over each parva's
`*_parva_pdftotext.txt`; orphans classified by context heuristics
(previous-line state, Devanagari fraction, banner proximity). Line numbers
are Python `splitlines()` numbers (form-feeds split too, so they drift
ahead of grep/sed numbers deep in the files).

## Before fixes (baseline)

| parva | rows | orphans | verse_wrap_en | sanskrit_fragment | commentary_rubric | prose_candidate |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 6,785 | 12,358 | 9,772 | 158 | 2,235 | 2,316 |
| 2 | 2,689 | 5,020 | 3,952 | 79 | 894 | 898 |
| 3 | 6,900 | 29,916 | 11,483 | 11,309 | 2,504 | 5,474 |

## Real parser losses found in `prose_candidate`

1. **Joint commentary headers** the `COMMENTARY` regex missed:
   `1.1.66 & 68 (…):`, `1.18.46, 49 (…):`, `1.30.21–22, 24–25 (…):`,
   `2.8.16–17, 20 (…):`, `3.12.11, 14–15 (…):` — 10 `&` + 11 comma-joint
   headers corpus-wide, each orphaning its entry and wrapped lines.
2. **Range-less titled commentary blocks** after `COMMENTARY` banners:
   e.g. the Nalopākhyāna essay block in Vana ("The Quiet Threshold of the
   Nalopākhyāna: …", "Textual and Narrative Architecture: …"), Adi's
   "Nīlakaṇṭha's Textual-Critical Preface to Adhyāya 22: …".
3. **Untitled banner-block prose**: e.g. Vana 3.78 commentary opening
   "With this chapter the Tīrthayātrāparva opens, …" with no title line.
4. **Banner rubrics** `(Nīlakaṇṭha · Devabodha · …)` after every
   `COMMENTARY` banner — now consumed as banner meta, not stored.

## Parser fixes (in `apparatus_fresh.py`)

- `COMMENTARY` regex: optional repeated joint refs `(?:\s*(?:&|,|and)\s*(?:ref|bare-verse))*`
  before the `(Title):`.
- After `COMMENT_BANNER`: rubric lines consumed; `TITLED_ENTRY`
  (`Title: prose…`) opens a range-less commentary row keyed to the last
  verse-block key seen (banner adhyāya fallback); untitled prose opens an
  "Untitled commentary" row. `expect_titled` clears on verse/chapter/
  spread/commentary starts.
- `parse_raw(..., orphan_lines=…)` optional collection (used by audits).
- Fixed a crash in `embed_rows` misses accounting (5-tuple unpack).

## After fixes (applied to `katha.duckdb`, granite embedded, 0 NULL)

| parva | rows | commentary | orphans | remaining classes |
|---|---:|---:|---:|---|
| 1 | 6,809 (+24) | 4,549 | 9,957 | verse_wrap_en 9,772 · sanskrit_fragment 80 · front_matter 97 · headers/short 8 |
| 2 | 2,694 (+5) | 1,796 | 4,119 | verse_wrap_en 3,952 · sanskrit_fragment 76 · front_matter 88 · headers 3 |
| 3 | 7,321 (+421) | 4,816 | 11,654 | verse_wrap_en 11,483 · sanskrit_fragment 75 · front_matter 88 · short 5 |

Remaining orphans are expected noise: wrapped English verse lines, Sanskrit
verse fragments (raw includes full SK text), front matter, runner headers.
`prose_candidate` ≈ 0.

Backup: `db-backups/katha_backup.pre-apparatusS1-20261219.db`.
Range-less rows are keyed to the last verse seen at the banner — an
approximation recorded here; titles preserve the entry identity.
