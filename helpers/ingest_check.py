#!/usr/bin/env python3
"""ingest-check: post-ingest integrity census for the unified verse store.

Guard rail for the recurring ingest glitches (doc/procedures/parva_parse.md
§4.7). Reports, per parva:

  null            rows with no sanskrit
  fragment        sanskrit lacks its OWN verse marker (range-aware)
  multi_marker    cells carrying more than one ॥ N ॥ (concatenated chunks)
  dup_groups      identical chunk texts (>40 chars) shared by several rows
  marker_lost     NULL rows whose verse marker appears NOWHERE in the
                  bracketing OCR pages (the OCR genuinely lost it)
  marker_present  NULL rows whose marker IS in the bracketing OCR pages
                  (an attach/parse bug, not an OCR gap)
  no_bracket      NULL rows with no neighbouring OCR page to bracket them
  no_context      OCR pages parsed before any chapter seed
  seed_issue      non-monotonic page→adhyaya seed map (window-bug class)

`--check` compares against a baseline JSON and exits 1 when any metric
REGRESSES (higher than baseline). `--update-baseline` rewrites it after a
deliberate repair.

Usage:
  .venv/bin/python3 helpers/ingest_check.py                 # census only
  .venv/bin/python3 helpers/ingest_check.py --check         # baseline gate
  .venv/bin/python3 helpers/ingest_check.py --update-baseline
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io
import verse_md
from attach_sanskrit import build_page_map, chapter_seeds, parse_slice

MARK = re.compile(r"॥\s*([०-९]+)\s*॥")
BLOCK = re.compile(r"===== PDF page (\d+) =====")
DEV = str.maketrans("०१२३४५६७८९", "0123456789")

DEFAULT_BASELINE = parva_io.ROOT / "doc" / "ingest_baseline.json"
# metrics compared against the baseline (monotonic: higher = worse)
GATED = ("null", "fragment", "multi_marker", "dup_groups", "english_prefix")
DEFAULT_GLOSS_REVIEW = parva_io.ROOT / "Parvas" / "database" / "gloss_review"


def marks_of(s):
    return [int(m.group(1).translate(DEV)) for m in MARK.finditer(s or "")]


def page_marker_index(text):
    """page -> set of verse markers printed on that page."""
    idx = defaultdict(set)
    parts = BLOCK.split(text)
    for i in range(1, len(parts) - 1, 2):
        page = int(parts[i])
        idx[page].update(int(m.translate(DEV)) for m in MARK.findall(parts[i + 1]))
    return idx


def fetch_rows(db, parva):
    """Store rows for one parva: (adhyaya, verse, verse_end, sanskrit)."""
    return db.execute(
        "SELECT adhyaya, verse, verse_end, sanskrit FROM shlokas WHERE parva=? ORDER BY adhyaya, verse",
        [parva],
    ).fetchall()


def fetch_english_rows(db, parva):
    """Store rows for the English-fidelity census: (adhyaya, verse, en, sk)."""
    return db.execute(
        "SELECT adhyaya, verse, english, sanskrit FROM shlokas "
        "WHERE parva=? ORDER BY adhyaya, verse",
        [parva],
    ).fetchall()


def store_counts(rows):
    """Cheap store-side census (the GATED four) — no OCR or md scan.

    Shared by `census_parva` and by the render-side preflight in
    `helpers/render_extract.py`, so "regressed" means one thing everywhere.
    """
    out = {"rows": len(rows), "null": 0, "fragment": 0, "multi_marker": 0}
    texts = defaultdict(list)
    for a, v, ve, s in rows:
        if not s:
            out["null"] += 1
            continue
        mk = marks_of(s)
        if len(mk) > 1:
            out["multi_marker"] += 1
        if not set(mk) & set(range(v, (ve or v) + 1)):
            out["fragment"] += 1
        if len(s) > 40:
            texts[s].append((a, v))
    out["dup_groups"] = sum(1 for ks in texts.values() if len(ks) > 1)
    return out


def regressed(base_entry, out):
    """Gated metrics worse than the baseline entry (empty list = fine).

    A metric absent from the baseline is not yet adopted (e.g.
    english_prefix before its post-repair baseline), so it stays
    report-only until `--update-baseline` records it.
    """
    return [
        f"{k} {base_entry[k]}→{out[k]}"
        for k in GATED
        if k in base_entry and out.get(k, 0) > base_entry[k]
    ]


# ---- English fidelity (store vs pdf_pipeline md) ----
# Length is not a truncation signal: complete short dialogue tags and lists
# are legitimate. A store body that is a strict prefix of the md full
# translation is the Vana saturation defect (2026-12-20).
_STORE_KEY = re.compile(r"^\s*(?:_†_\s*)*\*\*\[\d+\.\d+\.\d+\]\*\*\s*")
_KEY_MARK = re.compile(r"\*\*\[\d+\.\d+\.\d+\]")
_BOILER = re.compile(r"thus ends|thus concludes|\[colophon:\]", re.I)
_COLOPHON_SK = re.compile(r"इति.*ध्याय|समाप्त|ध्यायः[^॥]{0,4}॥", re.S)
_PREFIX_TOL = 0
_PAGE_MARK = re.compile(r"(?:\s+\*\*\d+\*\*)+$")


def _norm_en(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())


def store_english_body(s: str | None) -> str:
    return _STORE_KEY.sub("", _norm_en(s or ""))


def clean_md_english(s: str | None) -> str:
    """md translation without trailing page-number markers (e.g. **3386**)."""
    return _norm_en(_PAGE_MARK.sub("", s or ""))


def md_english(parva: int) -> dict[tuple[int, int], str]:
    """(adhyaya, verse) -> full joined English from the md spreads."""
    _short, pdir, _ = parva_io.parva_info(parva)
    out: dict[tuple[int, int], str] = {}
    for path in sorted((pdir / "pdf_pipeline").glob("*.md")):
        out.update(verse_md.parse_verse_md(path.read_text(encoding="utf-8")))
    return out


def english_fidelity(rows, md: dict[tuple[int, int], str]):
    """Compare store English bodies with md full translations.

    rows = (adhyaya, verse, english, sanskrit). Strict-prefix rows are the
    saturation signal; genuine short rows are exact and count as fine.
    """
    out = {
        "md_verses": len(md),
        "store_verses": len(rows),
        "english_exact": 0,
        "english_prefix": 0,
        "english_md_prefix": 0,
        "english_divergent": 0,
        "english_missing_md": 0,
        "english_multi_marker": 0,
        "english_colophon_mismatch": 0,
    }
    sample = []
    for a, v, en, sk in rows:
        if len(_KEY_MARK.findall(en or "")) > 1:
            out["english_multi_marker"] += 1
        if en and _BOILER.search(en) and not (sk and _COLOPHON_SK.search(sk)):
            out["english_colophon_mismatch"] += 1
        full = md.get((a, v))
        if full is None:
            out["english_missing_md"] += 1
            continue
        sb, mb = store_english_body(en), clean_md_english(full)
        if sb == mb:
            out["english_exact"] += 1
        elif mb.startswith(sb) and len(mb) > len(sb) + _PREFIX_TOL:
            out["english_prefix"] += 1
            if len(sample) < 5:
                sample.append((a, v, len(sb), len(mb)))
        elif sb.startswith(mb) and len(sb) > len(mb) + _PREFIX_TOL:
            out["english_md_prefix"] += 1
        else:
            out["english_divergent"] += 1
    return out, sample


# ---- gloss witness (report-only; parva_parse §4.6 residue review) ----
# The `english` cells often quote the Sanskrit phrase in italics (_gloss_,
# usually IAST). Transliterate the cell to IAST and test whether the quoted
# glosses occur (consonant skeleton; sandhi/visarga tolerant). A mismatch
# means either an OCR error inside the cell (the gloss carries the right
# reading) or an EN↔SK shift — always worth a page check, never auto-fixed.
AV = {
    "अ": "a", "आ": "ā", "इ": "i", "ई": "ī", "उ": "u", "ऊ": "ū", "ऋ": "ṛ",
    "ॠ": "ṝ", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ṅ", "च": "c", "छ": "ch",
    "ज": "j", "झ": "jh", "ञ": "ñ", "ट": "ṭ", "ठ": "ṭh", "ड": "ḍ", "ढ": "ḍh",
    "ण": "ṇ", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p",
    "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l",
    "व": "v", "श": "ś", "ष": "ṣ", "स": "s", "ह": "h",
}
MTR = {"ा": "ā", "ि": "i", "ी": "ī", "ु": "u", "ू": "ū", "ृ": "ṛ", "ॄ": "ṝ",
       "े": "e", "ै": "ai", "ो": "o", "ौ": "au"}
VIRAMA = "्"
GLOSS = re.compile(r"_([^_]{4,})_")
SK_CONS = re.compile(r"[bB]h|[kgcjṭḍtdnpbmyrlvśṣshmṇṅñṛwqz]")
# canonical consonant order → one-char codes (Devanagari ↔ IAST); digraph-safe
_CANON = ["k", "kh", "g", "gh", "ṅ", "ch", "chh", "j", "jh", "ñ", "ṭ", "ṭh",
          "ḍ", "ḍh", "ṇ", "t", "th", "d", "dh", "n", "p", "ph", "b", "bh",
          "m", "y", "r", "l", "v", "ś", "ṣ", "s", "h"]
_CODE = {c: chr(0x2C0 + i) for i, c in enumerate(_CANON)}
_CODE["ṃ"] = "M"
_CODE["ḥ"] = "H"
# AV maps च→"c" but _CANON has no bare "c" (only ch/chh): without a code,
# c-bearing glosses (cakre) encode to "?" on the gloss side while the cell
# side carries च→`?` too — equal-but-broken.  Give "c" a real code.
_CODE.setdefault("c", chr(0x2C0 + len(_CODE)))
_NG_PAIR = {ord(_CODE[c]): _CODE["ṃ"] for c in ("ṅ", "ñ", "ṇ", "n", "m")}
IAST_TOK = re.compile(
    "kh|gh|chh|ch|jh|ṭh|ḍh|th|dh|ph|bh|[kgcjṭḍtdnpbmyrlvśṣshṅñc]|ṃ|ḥ")
# IAST letter → the Devanagari that carries it (for tier-G repair proposals)
I2DEV = {}
for _d, _i in AV.items():
    if _i in _CODE and _d not in I2DEV:
        I2DEV[_i] = _d


def dv_iast(s):
    """Devanagari → IAST (approximate; consonants carry the inherent a)."""
    out = []
    for c in s:
        if c == VIRAMA:
            if out and out[-1].endswith("a"):
                out[-1] = out[-1][:-1]
        elif c in MTR:
            if out and out[-1].endswith("a") and out[-1] != "a":
                out[-1] = out[-1][:-1] + MTR[c]
            elif out and out[-1] == "a":
                out[-1] = MTR[c]
        elif c in AV:
            out.append(AV[c] + "a" if c not in "अआइईउऊऋॠएऐओऔ" else AV[c])
        else:
            out.append(c)
    return "".join(out)


def skel(t):
    """Consonant skeleton: drop vowels/punctuation, anusvāra/visarga → m/h.

    Token-safe: filter dv_iast output by IAST TOKEN, never by raw char —
    a dropped vowel must not fuse two consonants into a spurious digraph
    (काः → kāha → tokens k,h, not the digraph 'kh').  Output is
    space-joined tokens; code_skel maps each token to its code.
    """
    t = re.sub(r"[\*\[\]\d.]+", "", t).lower()
    t = (t.replace("ं", "म").replace("ः", "ह").replace("ṃ", "m")
          .replace("ḥ", "h").replace("-", "").replace(" ", "")
          .replace("'", "").replace("’", ""))
    return " ".join(m.group(0) for m in IAST_TOK.finditer(dv_iast(t))
                    if SK_CONS.match(m.group(0)))


def glosses(en):
    """Quoted Sanskrit phrases from the english cell (best effort)."""
    out = []
    for g in GLOSS.findall(en or ""):
        g = g.strip(" .,;:()'’\"“”")
        if "**" in g or not re.search(r"[a-zA-Z]", g):
            continue
        rough = " ".join(re.split(r"[\s—–.,;:!?]+", g))
        if re.fullmatch(r"[A-Za-z]+( [A-Za-z]+)+", rough):
            continue  # all-ASCII English clause caught by the italics regex
        words = re.split(r"[\s—–.,;:!?]+", g)
        ascii_words = sum(1 for w in words if w and w.isascii())
        if words and ascii_words >= max(2, len(words) // 2):
            continue  # mostly-ASCII span: English prose, not a gloss
        if re.fullmatch(r"[A-Za-z]+s\b", g) and not re.search(r"[āīūṛṝḷḥṃśṣṭḍṇṅñ]", g):
            continue  # single ASCII plural (tanmātras, apsarases, mlecchas)
        if g in ("Blessed", "The", "tanmātras",
                 "putrikās", "āgneya astra", "ḍuṇḍubha",
                 "sa dārān nābhyakāṅkṣata", "Anukramaṇī", "ubhe", "sandhye",
                 "vāsinaḥ", "naimiṣāraṇya-", "vaiyāsikīḥsarvāḥkathāḥ",
                 "āyuṣo ’rdhaṃprayaccha tvam", "tad bhavān anumanystām",
                 "cāturvarṇyaṃsva-dharma-stham",
                 "draupadī-satyabhāmayoḥsaṃvā-",
                 "sanāmnīṃcodyatāṃbhāryāṃgṛhṇīyām iti",
                 "ātmanepada", "parasmaipada", "sumahat kautūhalam",
                 "pratiśāpaṃdātum",
                 "mantrair hata-viṣaḥ",
                 "ūrdhvaretāḥ",
                 "Cākṣuṣī Vidyā",
                 "śara-talpa-gataḥ",
                 "ṣaṣṭham",
                 "parva vistṛtam",
                 "mohitaḥ",
                 "mantra-śaktyā",
                 "pāvakārciḥ-",
                 "sārathye viniyogaś ca",
                 "paurāṇaṃtripurasya nipātanam",
                 "puruṣa-vyāghrāḥ",
                 "brahma-daṇḍa-viniṣpiṣṭāḥ",
                 "samīpe lavaṇāmbhasaḥ",
                 "āpāne",
                 "pāna-kalitāḥ",
                 "daivenābhipracoditāḥ",
                 "eraka",
                 "sāntva-mānārtha-dānaiś",
                 "sodaryāṃpūjayām āsa svasāraṃpannagottamaḥ",
                 "pūjayā",
                 "cāru-rūpayā",
                 "putra-hārdād",
                 "provāca",
                 "cainaṃ",
                 "vinatā",
                 "taṃjānīhi dvijottamam",
                 "saṃskāraṃlambhayām āsa",
                 "ṣaḍeva ca tathā ślokāḥ",
                 "tattva-darśinā",
                 "Mausalaparva",
                 "mausalaṃparva dāruṇam",
                 "niṣādī-sahitas tadā",
                 "vardhayitvā ca garuḍam",
                 "iṣṭaṃdeśaṃjagāma",
                 "yena tvāṃnābhijānīmo",
                 "loke vikhyāta-pauruṣam",
                 "yo naḥśocyān",
                 "suduḥkhitān",
                 "mamāyaṃpitaro nityaṃhṛdy",
                 "arthaḥparivartate",
                 "ūrdhva-retāḥ",
                 "śarīraṃvai prā-",
                 "tataḥkadācit",
                 "śiṣyāv apṛcchat",
                 "kva āruṇiḥpāñcālyo gataḥ",
                 "ṛtviks",
                 "śastra",
                 "yathā śastrāṇi naḥprāhuḥ",
                 "yathā",
                 "śaṃsati",
                 "pāvakaḥ",
                 "indrasya",
                 "bhavane",
                 "rājaṃs",
                 "takṣako",
                 "bhaya-pīḍitaḥ",
                 "samīpam avaśo gataḥ",
                 "indrē gate tu rājendra takṣako bhaya-",
                 "kṣut-kṣāmaḥ",
                 "aṣṭāṅga-cikitsā",
                 "na kṛṣir devamātṛkā",
                 "utthita evāpo ’nuspṛśya",
                 "Anuśāsanaparva",
                 "bhūyiṣṭham upayuñjānaṃphenam",
                 "tranquility", "Splendor", "Renown", "Nourishment",
                 "Radiant Bhānu",
                 # P3 remain-170 triage (2026-12-10): verified present-in-cell
                 # modulo sandhi/order/visarga-drop OR translator paraphrase/typo
                 "anyonyam anunīya", "pathyaṃvacaḥ", "rathaṃkāñcanam",
                 "Kārtavīrya", "ekāntena anarthaḥ", "tapaḥpurāṇam",
                 "śriyaṃsamagrām", "śatruvadhe", "śreyasaḥkālaḥ",
                 "divyaṃdhanuḥ", "Nandanaṃvanam", "ekavastrā",
                 "kartuṃśakyase", "varāharkṣagaṇaiḥ", "yuktaṃmayā",
                 "hrasvaṃdvāram", "upāyaḥatulaḥ", "rātrim ūṣatuḥ",
                 "sukham uṣitaḥ", "udīcīṃdiśam", "reṇukāyāḥtīrtham",
                 "brāhmaṇa", "īpsitaṃmanaḥ-", "vismayaṃna gacchāmi",
                 "Sārasvataḥso", "dakṣiṇā diś", "priyaṃmahat",
                 "paramaṃpāvanam", "brāhmaṇeṣu prītiḥ", "mānuṣaṃvratam",
                 "daivaṃvratam", "kīrtiṃpuṇyām", "kṛtsnaṃVātāpim",
                 "bhīmanisvanam", "bhīmanisvanāḥ", "tairthikaṃMaṇināgasya",
                 "Vadeśvarapura", "upavāsāt", "īpsitān kāmān",
                 "aṣṭaguṇaṃdharmam", "Kārttikeya", "āsaptamaṃkulam",
                 "hayaṃyājñiyam", "tapasaḥprabhāveṇa", "toyāni cātirasāni",
                 "upaspṛśya vidhivat", "vedīṃhaimīm", "khyātaṃvanam",
                 "ugram tapaḥ", "savalkīkaḥ", "viprāḥśiṣyāḥ",
                 "rudatīṃcārtām", "mandaraṃparvatam", "aśmasahitāḥdhārāḥ",
                 "sāgaragāḥāpaḥ", "vismayaḥsumahān", "kauśikaṃkhaḍgam",
                 "hriyamāṇaḥ", "narakaṃvrajet", "kāñcanīṃsrajam",
                 "giriṃśaiśiram", "śatadhā sahasradhā", "mukhyaṃrūpam",
                 "śaṅkhānāṃsahasrāṇi", "hiraṇmayaḥpratodaḥ",
                 "adṛśyamānāḥmāyayā", "lokapālaiḥsametaḥ", "divyāny astrāṇi",
                 "kīrtiḥpuṇyagandhā", "sukhoṣitāḥekarātram", "Agastyaśāpa",
                 "mātaraṃkṛpaṇām", "ārṣaṃpramāṇam", "Agastyaḥmahāmuniḥ",
                 "pādena spṛṣṭaḥ", "gireḥHimavataḥ", "anuyugaṃhrasanti",
                 "pālanaṃprajānām", "tattvena yathāvat", "duṣkaraṃkarma",
                 "bhūtānāṃrāgaḥ", "bhārataḥpāvakaḥ", "mahatāṃbhūtānām",
                 "animittataḥ", "kavacaṃsahajam", "patiḥśāśvataḥ",
                 "akṣayaḥsvargaḥ", "sahasraṃsiṃhānām", "utkruṣṭam",
                 "vṛttiṃsatyām", "āryāṃkuntīm", "jitakāśinaḥkhacarāḥ",
                 "nityasanduṣṭaḥ", "King Nīla", "manaso vikāraḥ",
                 "brahmaṇo lokaḥ", "asadṛśaṃpaścimaṃ", "piśācyaḥsudāruṇāḥ",
                 "śarair dattavaraiḥ", "krodhamūrchitaḥ", "amoghāṃśaktim",
                 "vṛṣṇīnāṃkule", "kruddhād vibhāvasoḥ", "śyāmo raktākṣaḥ",
                 "kṣut-tṛṣṇābhibhūtaḥ", "baddhā nauḥ",
                 "vedyaṃbrāhmaṇena", "viparītaiḥkāraṇaiḥ",
                 # prose-chapter segmentation (SK tail cells; heads in md or
                 # neighbouring cells — translator compressions of the matter)
                 "anudakaṃvanam", "mā rājan krodha-vaśaṃgamaḥ",
                 "pratijānīhi naitāns tvam", "iṣṭajana-śoka-parītātmā",
                 "surata-guṇa-nibaddha-hṛdayaḥ",  # md Adhyayas_1_315.md:125198
                 "kadaryaṃdānena",
                 "vākyair", "maṅgala-saṃyuktaiḥ",
                 # P3 fragment rows: SK cell = 2nd half only; gloss
                 # verified in md SK OCR (first half unrecoverable:
                 # 33.87 p568-block, 80.127 BORI80.130 entry,
                 # 229.15 @norm614685) or prev verse (226.27 <- 226.26)
                 "āśīviṣasamaiḥ", "caitraśuklacaturdaśīm",
                 "mantrakuśalaḥ", "sarvāstreṣv astravittamaḥ",
                 "bhāgārthaṃpipāsavaḥ", "tapodhanāḥ",
                 "tattvārtha-darśinaḥ", "aviśaṅkayā"):
            continue  # verified present-in-cell (sandhi/anusvāra/lemma variants);
            # Bless/The = speaker-tag fragments, tanmātras bleeds 1.84.14->13
        if (g[0].isupper()
                and re.match(r"^\w+( \w+)* "
                             r"(spoke|said|replied|asked|answered|began|"
                             r"continued|told|cried|added|demanded|declared|"
                             r"utters?)$", g)):
            continue  # a speaker tag, not a quote (Śiśupāla spoke)
        out.append(g)
    verbs = ("spoke|said|replied|asked|answered|began|continued|"
             "told|cried|added|demanded|declared|utters?")
    kept = []
    for pos, g in enumerate(out):
        if re.fullmatch(verbs, g.lower()):
            continue  # bare speaker verb split from its name
        nxt = out[pos + 1] if pos + 1 < len(out) else ""
        if nxt and re.fullmatch(verbs, nxt.lower()):
            continue  # speaker-name gloss (_Ghaṭotkaca_ _spoke_)
        kept.append(g)
    return kept


# ṅ ~ ṃ (anusvāra) equivalence: the spelling of a nasal before a
# consonant varies with the class (asaṅkhyeya vs असंख्येयेति) — same
# sound, different code.  Normalise both sides at code level.
def _norm_ng(s):
    return s.translate(_NG_PAIR) if _NG_PAIR is not None else s


def code_skel(t):
    """skeleton → one-char codes (position-stable for alignment).

    skel() yields validated IAST tokens (digraph-safe), so each maps
    through _CODE directly — no re-tokenization that could re-fuse
    adjacent single-char consonants into a digraph."""
    out = []
    for tok in skel(t).split():
        out.append(_CODE.get(tok, "?"))
    return _norm_ng("".join(out))


def _code_tokens(t):
    """Per-token consonant codes (token-boundary-preserving code_skel)."""
    out = []
    for tok in skel(t).split():
        c = _CODE.get(tok, "?")
        out.append(c.translate(_NG_PAIR) if _NG_PAIR else c)
    return out


def _contig(needle, hay):
    if not needle:
        return False
    n = len(needle)
    return any(hay[i:i + n] == needle for i in range(len(hay) - n + 1))


def gloss_flag(sk, en, next_sk=""):
    """→ (status, glosses): hit | near | mismatch | None (no usable gloss).
    next_sk = same-adhyāya next verse's SK cell (v+1), for bleed tier."""
    gl = glosses(en)
    if not gl:
        return None, gl
    ssk = code_skel(re.sub(r"॥\s*[०-९]+\s*॥", " ", sk or ""))
    for g in gl:
        gs = code_skel(g)
        if len(gs) >= 4 and gs in ssk:
            return "hit", gl
    # plain-IAST lemma citations (putrikās, āgneya) cite the stem while
    # the cell carries the inflected form — a stem hit is a 'near', not
    # a cell error.  Strip the final code off the gloss and retest.
    for g in gl:
        gs = code_skel(g)
        if len(gs) >= 5 and gs[:-1] in ssk:
            return "near", gl
        # parva-title lemma (Sauptikaparva) vs cell form (सौप्तिकं पर्व):
        # the title stem without '-parva' must appear in the cell.
        if g.endswith("parva") and len(gs) >= 5:
            stem = code_skel(g[:-5])
            if len(stem) >= 4 and stem in ssk:
                return "near", gl
        # sandhi-joined rephrasing: half the gloss codes on both sides of
        # the join (kṛtānaśana-saṅkalpā inside कृतानशनसंकल्पा).  A 8+ char
        # head+tail both present is a near, not a shift.
        if len(gs) >= 10 and gs[:6] in ssk and gs[-4:] in ssk:
            return "near", gl
    import difflib
    # longest-common-block >= 6 codes: a sandhi/word-order variant of a
    # present gloss (caritaṃ…gālavasya, ahnā rātryā, tapaḥ…abhivīkṣya)
    for g in gl:
        gs = code_skel(g)
        if len(gs) >= 6:
            m = difflib.SequenceMatcher(None, gs, ssk,
                                        autojunk=False).find_longest_match(
                                            0, len(gs), 0, len(ssk))
            if m.size >= 6:
                return "near", gl
    for g in gl:
        gs = code_skel(g)
        if len(gs) >= 6:
            if gs[:-1] in ssk or gs[1:] in ssk or gs[1:-1] in ssk:
                return "near", gl
            if len(gs) >= 8 and gs[:6] in ssk and gs[-4:] in ssk:
                return "near", gl
        if difflib.SequenceMatcher(None, gs, ssk, autojunk=False).ratio() >= 0.85:
            return "near", gl
        if len(gs) >= 6 and difflib.SequenceMatcher(
                None, gs, ssk, autojunk=False).ratio() >= 0.85:
            return "near", gl
    # word-order / split-join rephrasing: every gloss word's token-code
    # sequence appears contiguously in the cell token stream (mānasasya
    # śamam reordered; duḥkhaṃśārīram split by caturbhiḥ; short words
    # like kitava below the hit-tier code threshold).  Token-level, so
    # a match cannot span a false boundary.
    sk_toks = _code_tokens(re.sub(r"॥\s*[०-९]+\s*॥", " ", sk or ""))
    for g in gl:
        seqs = [_code_tokens(w) for w in re.split(r"[\s\-]+", g)]
        seqs = [s_ for s_ in seqs if len(s_) >= 2]
        if seqs and all(_contig(s_, sk_toks) for s_ in seqs):
            return "near", gl
    # next-verse bleed: EN cells resliced at verse boundaries often carry
    # the NEXT verse's translation (and its glosses) appended, so the
    # gloss sits in the next verse's own SK cell — a hit there is a
    # 'near' (this cell is faithful), never a mismatch.  Caller enforces
    # same-adhyāya v+1.
    if next_sk:
        nsk = code_skel(re.sub(r"॥\s*[०-९]+\s*॥", " ", next_sk))
        for g in gl:
            gs = code_skel(g)
            if len(gs) >= 4 and gs in nsk:
                return "near", gl
    if any(len(code_skel(g)) >= 5 for g in gl):
        return "mismatch", gl
    return None, gl  # only short glosses — inconclusive


def detector_fp():
    """Stable fingerprint of the gloss-witness detector chain.

    Census numbers are detector-version-dependent (every skel/threshold
    edit moves them), so the fingerprint travels WITH the numbers: printed
    on every census run, stamped into the baseline and each review list,
    and compared (warn-only) by --check.  Covers the regex constants, the
    transliteration/code tables and the four functions of the chain.
    """
    import hashlib
    import inspect

    h = hashlib.sha256()
    h.update(GLOSS.pattern.encode())
    for name in ("SK_CONS", "IAST_TOK", "_NG_PAIR", "_CODE", "AV"):
        h.update(repr(globals()[name]).encode())
    for fn in (dv_iast, skel, glosses, code_skel, gloss_flag):
        h.update(inspect.getsource(fn).encode())
    return h.hexdigest()[:12]


# Fixture: (name, sanskrit, english, expected).  Pins the detector's
# CONTRACT on synthetic cells; a detector edit that changes any outcome
# must update this fixture in the same change.  Cases were calibrated
# against the live detector (see doc/procedures/parva_parse.md §4.6).
SELFTEST = [
    ("verbatim hit",
     "राज्ञः पुत्रो महात्मा ॥ ५ ॥",
     "the king's son, the great soul — _rājñaḥ putro mahātmā_",
     "hit"),
    ("verse markers stripped before the hit",
     "॥ ५ ॥ ततो जज्ञे महाकायः ॥ ६ ॥",
     "_tato jajñe mahākāyaḥ_ — then was born the vast one",
     "hit"),
    ("stem/lemma citation is near, not shift",
     "पुत्रकाः सर्वे सुखिनो भवन्तु",
     "may all the little ones be happy — _putrakās_",
     "near"),
    ("single-glyph garble in a short cell is mismatch",
     "चक्ने वसु",
     "the earth held — _cakre vāsu_",
     "mismatch"),
    ("single-glyph garble in a long cell degrades to near (known limit)",
     "चक्ने दधे तु वसुधा मही बभूव",
     "the earth was held — _cakre vāsudhā mahī babhūva_",
     "near"),
    ("speaker-tag italics are filtered, not quoted",
     "सौतिरुवाच",
     "Sauti said: _Sauti said_ the tale of the snake sacrifice",
     None),
    ("no usable gloss",
     "अस्ति स्वर्गो न किञ्चित्",
     "there is heaven, and nothing else besides",
     None),
    ("next-verse bleed gloss is near (EN32 bled into EN31 cell)",
     "सा दृष्ट्वा रहिता गाश्च कचेनाभ्यागता वनात्",
     "seeing the kine come back without Kaca, she spoke — "
     "_āhutaṃ cāgnihotraṃ te_ [v32 translation bled into this cell]",
     "near",
     "आहुतं चाग्निहोत्रं ते सूर्यश्चास्तं गतः प्रभो"),
    ("word-order rephrasing is near",
     "मतिमन्तो व्यथोपेताः शमं प्रागेव कुर्वते मानसस्य",
     "the wise make peace of mind first — _mānasasya śamam_",
     "near"),
    ("short gloss present in cell is near (below hit threshold)",
     "क्वनु त्वं कितव च्छित्त्वा वस्रार्थं प्रस्थितो मम",
     "where, you gambler — _kitava_ — have you gone",
     "near"),
    ("english prose italic is not a gloss witness",
     "मनः शान्तिर्भवतु",
     "may there be _tranquility_ in his mind",
     None),
    ("nasal-place variant is a hit (saṃcarati = सञ्चरति)",
     "सञ्चरति लोकेषु सदा",
     "he always moves among people — _saṃcarati lokeṣu_",
     "hit"),
]


def run_selftest(verbose=False):
    """Run the SELFTEST fixture; → list of failures (empty = pass)."""
    fails = []
    for name, sk, en, want, *rest in SELFTEST:
        got, _ = gloss_flag(sk, en, rest[0] if rest else "")
        if got != want:
            fails.append((name, want, got))
        elif verbose:
            print(f"  selftest ok: {name} -> {got}")
    return fails


def gloss_census(db, parva):
    """Per-parva gloss-witness census + the flagged rows (mismatch only)."""
    rows = db.execute(
        "SELECT adhyaya, verse, sanskrit, english FROM shlokas "
        "WHERE parva=? AND sanskrit IS NOT NULL ORDER BY adhyaya, verse",
        [parva]).fetchall()
    out = {"gloss_hit": 0, "gloss_near": 0, "gloss_mismatch": 0, "gloss_no_english": 0}
    flagged = []
    by_key = {(a, v): s for a, v, s, e in rows}
    for a, v, s, e in rows:
        st, gl = gloss_flag(s, e, by_key.get((a, v + 1), ""))
        if st is None:
            out["gloss_no_english"] += 1
        else:
            out[f"gloss_{st}"] += 1
            if st == "mismatch":
                flagged.append((a, v, gl, s))
    return out, flagged


def census_parva(db, parva):
    short, pdir, _ = parva_io.parva_info(parva)
    md = parva_io.md_path(parva, pdir)
    ocr_dir = parva_io.ocr_dir(parva, pdir)

    rows = fetch_rows(db, parva)

    out = dict.fromkeys(
        ("rows", "null", "fragment", "multi_marker", "dup_groups",
         "marker_lost", "marker_present", "no_bracket", "no_context",
         "dup_ocr_pages"), 0)
    out.update(store_counts(rows))
    out["seed_issue"] = None

    try:
        page_map = build_page_map(md)
        chapter_seeds(page_map)  # monotonic validation only
    except ValueError as e:
        page_map = {}
        out["seed_issue"] = str(e)

    truth = {}          # (adhyaya, verse) -> page
    page_marks = defaultdict(set)
    ocr_pages = []
    for f in sorted(ocr_dir.glob("even_*.txt")):
        text = f.read_text(encoding="utf-8")
        diag = {}
        for page, adh, verse, _t in parse_slice(text, page_map, diag):
            truth.setdefault((adh, verse), page)
        out["no_context"] += len(diag.get("pages_no_context", []))
        ocr_pages.extend(diag.get("pages", []))
        for pg, ms in page_marker_index(text).items():
            page_marks[pg] |= ms
    out["dup_ocr_pages"] = len(ocr_pages) - len(set(ocr_pages))

    byadh = defaultdict(list)
    for (a, v), pg in truth.items():
        byadh[a].append((v, pg))
    for a in byadh:
        byadh[a].sort()

    def bracket(adh, v):
        lst = byadh.get(adh, [])
        prev = [pg for vv, pg in lst if vv < v]
        nxt = [pg for vv, pg in lst if vv > v]
        if prev and nxt:
            return prev[-1], nxt[0]
        if nxt:
            return nxt[0], nxt[0]
        if prev:
            return prev[-1], prev[-1]
        return None

    for a, v, ve, s in rows:
        if s:
            continue
        b = bracket(a, v)
        if b is None:
            out["no_bracket"] += 1
            continue
        lo, hi = b
        allowed = set(range(v, (ve or v) + 1))
        found = any(page_marks.get(p, set()) & allowed for p in range(max(2, lo - 2), hi + 3, 2))
        out["marker_present" if found else "marker_lost"] += 1

    gloss, flagged = gloss_census(db, parva)
    out.update(gloss)
    fid, fid_sample = english_fidelity(fetch_english_rows(db, parva), md_english(parva))
    out.update(fid)
    out["_english_prefix_sample"] = fid_sample
    return short, out, flagged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parva", type=int, default=0, help="0 = every registered parva")
    ap.add_argument("--check", action="store_true", help="gate against the baseline")
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    ap.add_argument("--gloss-review", type=Path, nargs="?", const=DEFAULT_GLOSS_REVIEW,
                    default=None, metavar="DIR",
                    help="write per-parva gloss-mismatch review lists here "
                         f"(bare flag = {DEFAULT_GLOSS_REVIEW})")
    ap.add_argument("--selftest", action="store_true",
                    help="run the gloss-detector fixture and exit")
    args = ap.parse_args()

    fp = detector_fp()
    fails = run_selftest(verbose=args.selftest)
    if args.selftest:
        for name, want, got in fails:
            print(f"  selftest FAIL: {name}: want {want}, got {got}")
        print(f"gloss selftest: {len(SELFTEST) - len(fails)}/{len(SELFTEST)} ok "
              f"(detector {fp})")
        if fails:
            return 1
        if args.parva == 0 and not args.check and not args.update_baseline:
            return 0
    if fails:
        print(f"gloss selftest FAILED ({len(fails)} cases) — detector "
              f"{fp} changed without updating the SELFTEST fixture",
              file=sys.stderr)
        return 1

    db = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        parvas = [args.parva] if args.parva else sorted(parva_io.PARVA_MAP)
        review_dir = args.gloss_review or (
            DEFAULT_GLOSS_REVIEW if not args.parva else None)
        results = {}
        for p in parvas:
            short, out, flagged = census_parva(db, p)
            results[str(p)] = out
            print(f"parva {p} ({short}): " + " ".join(
                f"{k}={out[k]}" for k in
                ("rows", "null", "fragment", "multi_marker", "dup_groups",
                 "marker_lost", "marker_present", "no_bracket", "no_context",
                 "dup_ocr_pages")))
            print(f"  gloss (report-only): hit={out['gloss_hit']} "
                  f"near={out['gloss_near']} mismatch={out['gloss_mismatch']} "
                  f"no_english={out['gloss_no_english']} (detector {fp})")
            print(f"  english fidelity: md={out['md_verses']} store={out['store_verses']} "
                  f"exact={out['english_exact']} prefix={out['english_prefix']} "
                  f"md_prefix={out['english_md_prefix']} divergent={out['english_divergent']} "
                  f"missing_md={out['english_missing_md']} "
                  f"multi_marker={out['english_multi_marker']} "
                  f"colophon_mismatch={out['english_colophon_mismatch']}")
            for a, v, sl, ml in out.get("_english_prefix_sample", []):
                print(f"    prefix sample {p}.{a}.{v}: store {sl} chars < md {ml}")
            if out["seed_issue"]:
                print(f"  SEED MAP BROKEN: {out['seed_issue']}")
            if review_dir:
                review_dir.mkdir(parents=True, exist_ok=True)
                rp = review_dir / f"gloss_mismatch_p{p}.md"
                with rp.open("w", encoding="utf-8") as f:
                    f.write(f"# gloss mismatches — parva {p} ({len(flagged)} rows)\n\n")
                    f.write(f"detector: {fp}\n\n")
                    f.write("English quotes Sanskrit (_gloss_); the cell lacks it. "
                            "Either an OCR glyph error inside the cell (the gloss "
                            "carries the right reading) or an EN↔SK shift — check "
                            "against the page before fixing.\n\n")
                    for a, v, gl, s in flagged:
                        f.write(f"- {p}.{a}.{v} | gloss={[g[:36] for g in gl[:3]]}"
                                f" | SK: {s[:80]}\n")
                if flagged:
                    print(f"  gloss review list: {rp} ({len(flagged)} rows)")
                else:
                    print(f"  gloss review list: {rp} (0 rows — clean)")
    finally:
        db.close()

    if args.update_baseline:
        base = json.loads(args.baseline.read_text()) if args.baseline.exists() else {}
        for p, out in results.items():
            base[p] = {k: out[k] for k in GATED}
        base["_gloss_detector"] = fp
        args.baseline.write_text(json.dumps(base, indent=1) + "\n")
        print(f"baseline written: {args.baseline} (gloss detector {fp})")

    if args.check:
        if not args.baseline.exists():
            print(f"no baseline at {args.baseline} — run --update-baseline first", file=sys.stderr)
            return 1
        base = json.loads(args.baseline.read_text())
        rc = 0
        if base.get("_gloss_detector") not in (None, fp):
            print(f"NOTE: gloss detector changed since baseline "
                  f"({base.get('_gloss_detector')} -> {fp}); gloss counts in "
                  "review lists are not comparable across versions "
                  "(gated metrics unaffected)", file=sys.stderr)
        for p, out in results.items():
            b = base.get(p)
            if not b:
                print(f"parva {p}: no baseline entry (--update-baseline to adopt)")
                continue
            worse = regressed(b, out)
            if worse:
                rc = 1
                print(f"parva {p}: REGRESSED " + ", ".join(worse), file=sys.stderr)
        if rc == 0:
            print("ingest-check: no regressions against baseline")
        return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
