# Sanathanam OKF ontology: node and edge conventions

> Scope: Markdown/JSON-Schema conventions only. This is not an RDF store, OWL
> ontology, or SHACL validation graph; it borrows the information-modeling
> posture of findata-graph (explicit node types, relationship predicates,
> controlled vocabularies) without semantic-web machinery. The machine-checked
> artifacts remain the JSON schemas under `doc/okf/` and the DuckDB stores
> rebuilt from source.

## Nodes

| node type | meaning | live anchor / evidence |
|---|---|---|
| `parva` | One of the 18 Mahābhārata books | `PARVA_REGISTRY` in `helpers/parva_io.py`; `parva` columns in stores |
| `upaparva` | Named sub-parvan within a parva | `upaparva` in story frontmatter and `shlokas`; story filename prefix |
| `adhyaya` | Chapter number within a parva | `adhyaya` columns in `shlokas`, `sections`, `apparatus` |
| `verse` | Numbered Sanskrit verse cell in a parva/adhyaya | `shlokas` table in `Parvas/database/shlokas.duckdb` |
| `shloka_chunk` | Retrieval chunk derived from verse text | `shloka_chunks` table (derived; never hand-edited) |
| `story` | A rendered story markdown file with frontmatter | `Parvas/*/stories/*.md`; `doc/okf/story.v1.json` |
| `story_section` | One `##`-headed section of a story file | `sections` table in `katha.duckdb`; `section_kind` column |
| `apparatus_note` | Chapter/spread/commentary note from the critical apparatus | `apparatus` table in `katha.duckdb`; `doc/okf/apparatus.v1.json` |
| `judge_verdict` | Recorded bulk-judge verdict with content hash | `doc/improvements/bulk_judge/bulkjudge_*.json`; verdict files in scratch dirs |

## Edges

| edge | direction | meaning / realization |
|---|---|---|
| `contains` | parva → upaparva → adhyaya → verse | Structural containment encoded by the grouping keys (`parva`, `upaparva`, `adhyaya`, `verse`) in `shlokas`. |
| `renders` | story → verse / range | A story's own rendered verse range: frontmatter `citations[]` entry with `kind: primary`; each verse blockquote is verbatim store text. |
| `cites` | story → verse / range | Explicit narrative claim or cross-reference outside the file's own range: frontmatter `citations[]` with `kind: claim`; rendered story section context comes from `story_citations`. |
| `quotes` | story → verse | Verse text quoted in a blockquote (`story_quotes.parse_story_quotes`), or an explicitly out-of-range blockquote citation with `kind: quoted`. |
| `cross_references` | story → story | Relative markdown links on `> **Chain:**` lines and prose "What Comes Next" pointers. |
| `variant_of` | verse / recension witness → BORI CE verse / range | Recension-labelled apparatus notes (`BORI`, `CE`, `NK`, `KM`, `Vulgate`) and frontmatter citation optional `recension`/`bori_ce` fields; labels are preserved, not normalized away. |
| `has_apparatus` | verse / adhyaya → apparatus_note | `apparatus` table rows in `katha.duckdb`; `kind` is `chapter`, `spread`, or `commentary`. |
| `reviewed_by` | story → judge_verdict | Bulk-judge ledger entry carrying `sha256_at_verdict` and `fail_history`; freshness checked by `helpers/judge_ledger.py --check`. |

## Derived citation edges (`story_citations`)

`Parvas/database/katha.duckdb` carries the derived read-only table
`story_citations(story_file, section_kind, parva, adhyaya, verse_start,
verse_end, relation)`. Rows are rebuilt from story frontmatter `citations[]`
(where `section_kind` is NULL because the citation is file-level and
`relation` is the citation kind) and from blockquote quotes (where
`section_kind` is the enclosing `##` heading's controlled kind and
`relation` is `quoted`). The table is a rebuildable projection, never
hand-edited truth: edit the story markdown or frontmatter and rerun
`katha_fresh.py --update`/`--apply`. `katha_query.py --citing P.A.V` and
`master_query.py --citing P.A.V` query it for reverse lookup.

## Controlled vocabularies

Live truth is in code, not in this document:

- `parva_names`: `PARVA_REGISTRY` / `PARVA_SHORTS` in `helpers/parva_io.py`
  (the story and apparatus JSON schemas must carry the same enum).
- `upaparva_names`: `UPAPARVA_REGISTRY` / `UPAPARVA_SLUGS` in
  `helpers/parva_io.py` (observed story slugs for currently ingested parvas).
- `node_types`, `edge_types`, `section_kinds`, `citation_kinds`,
  `apparatus_kinds`: `helpers/validators/ontology.py`.
- `story.v1.json` / `apparatus.v1.json` enums must match the registries;
  `helpers/validators/static_checks.py` check 8 fails on any drift between
  this file's rosters, the schema enums, and the code registries.

<!-- roster: parva_names -->
`adi`, `sabha`, `vana`, `virata`, `udyoga`, `bhishma`, `drona`, `karna`, `shalya`, `sauptika`, `stri`, `shanti`, `anushasana`, `ashvamedhika`, `ashramavasika`, `mausala`, `mahaprasthanika`, `svargarohana`
<!-- /roster: parva_names -->

<!-- roster: upaparva_names -->
`anukramanika`, `parvasangraha`, `pauloma`, `astika`, `sambhava`, `poushya`, `pancaka`, `svayamvara`, `caitraratha`, `viduragamanarajyalabha`, `arjunavanavasa`, `khandavadaha`, `anudyutaparva`, `dyutaparva`, `jarasandhavadhaparva`, `digvijayaparva`, `sisupalavadhaparva`, `arghaharanaparva`, `mantraparva`, `kirmiravadhaparva`, `arjunabhigamanaparva`, `kairataparva`, `indralokabhigamanparva`, `nalopakhyanaparva`, `tirthayatratparva`, `jatasuravadhaparva`, `yaksayuddhaparva`, `nivatakavacayuddhaparva`, `ajagaraparva`, `markandeyasamasyaparva`, `draupadisatyabhamasamvadaparva`, `ghosayatratparva`, `mrgasvapnodabhavaparva`, `vrihidraunikaparva`, `draupadiharanaparva`, `ramopakhyanaparva`, `kundalaharanaparva`, `araneyaparva`, `gograhanaparva`, `kicakavadhaparva`, `pandavapravesaparva`, `vaivahikapava`, `virata`, `senodyogaparva`, `sanjayayanaparva`, `prajagaraparva`, `sanatsujataparva`, `yanasandhiparva`, `bhagavadyanaparva`, `sainyaniryapanaparva`, `ulukadutagamanaparva`, `rathatirathasankhyanaparva`, `ambopakhyanaparva`, `jambukhandavinirmanaparva`, `bhumiparva`, `bhagavadgitaparva`, `bhishmavadhaparva`, `dronabhishekaparva`, `samsaptakavadhaparva`, `abhimanyuvadhaparva`, `pratijnaparva`, `jayadrathavadhaparva`, `ghatotkacavadhaparva`, `dronavadhaparva`, `narayanastramoksaparva`
<!-- /roster: upaparva_names -->

<!-- roster: node_types -->
`parva`, `upaparva`, `adhyaya`, `verse`, `shloka_chunk`, `story`, `story_section`, `apparatus_note`, `judge_verdict`
<!-- /roster: node_types -->

<!-- roster: edge_types -->
`contains`, `renders`, `cites`, `quotes`, `cross_references`, `variant_of`, `has_apparatus`, `reviewed_by`
<!-- /roster: edge_types -->

<!-- roster: section_kinds -->
`storyline`, `translation`, `what_happens`, `word_by_word`, `imagery`, `human_moment`, `significance`, `story_analysis`, `recension`, `resonance`, `pipeline`, `other`
<!-- /roster: section_kinds -->

<!-- roster: citation_kinds -->
`primary`, `quoted`, `claim`
<!-- /roster: citation_kinds -->

<!-- roster: apparatus_kinds -->
`chapter`, `spread`, `commentary`
<!-- /roster: apparatus_kinds -->

## Ownership and rebuild rules

- Story markdown + frontmatter is the source of truth for story nodes and
  `renders`/`cites`/`quotes` edges.
- `shlokas.duckdb` is the source of truth for canonical verse cells and
  `contains` grouping; derived indexes (`sections`, `story_citations`,
  `apparatus` embeddings) are rebuilt from it plus story files.
- Frontmatter schema (`doc/okf/story.v1.json`) is the source contract for
  story metadata; `doc/okf/frontmatter_keys.md` is generated from it and
  `frontmatter_schema.py --check-doc` guards drift. The apparatus contract is
  `doc/okf/apparatus.v1.json` with generated `doc/okf/apparatus_keys.md` and
  `helpers/validators/apparatus_schema.py --validate-store` for DB rows.
- Code registries in `helpers/validators/ontology.py` and
  `helpers/parva_io.py` are the live vocabulary truth; this document's
  `<!-- roster: ... -->` blocks are checked against them, not vice versa.
- Generated concept notes under `doc/okf/concepts/<mode>/<scheme>/<concept>.md`
  render these registries in the four modes (`shloka`, `katha`, `parva`,
  `upaparva`) under `doc/okf/concept.v1.json`; static check 9 and
  `helpers/validators/okf_concepts.py --check` enforce two-way drift. Never
  hand-edit the generated notes — edit the registry and rerun `--apply`.
