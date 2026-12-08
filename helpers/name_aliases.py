#!/usr/bin/env python3
"""Query-side canonical-name alias expansion (search_enhancements.md P1.3).

Semantic vectors dilute proper names, and Sanskrit transliteration varies
(Śakuni / Sakuni / shakuni). For each query we detect canonical-name
groups (diacritic-folded, word-boundary matched) and produce a small set
of query variants that substitute sibling names, plus extra lexical terms
so the ILIKE/lexical leg also sees every form.

Groups are seeded from the Sabha golden misses (Karṇa, Śakuni, Draupadī,
Śiśupāla) plus the main Sabha cast. Word-boundary matching on folded
ascii keeps, say, "maya" from matching "mayasara" but does mean the map
is English-transliteration shaped (which is what our corpus stores).
"""
import re
import unicodedata

# folded ascii forms that refer to the same person — both anglicized
# spellings (krishna) and folded-IAST (Kṛṣṇa -> krsna) members, since
# the corpus mixes transliteration styles.
ALIAS_GROUPS = [
    {"karna", "radheya", "vaikartana", "vrisha", "vrsa"},
    {"duryodhana", "suyodhana"},
    {"krishna", "krsna", "krisna", "keshava", "kesava", "madhava",
     "govinda", "vasudeva", "achyuta", "acyuta", "upendra",
     "madhusudana", "janardana", "hrishikesha", "hrsikesa"},
    {"arjuna", "phalguna", "dhananjaya", "jishnu", "jisnu", "gudakesa"},
    {"bhima", "bheema", "vrikodara", "vrkodara", "bhimasena"},
    {"yudhishthira", "yudhisthira", "yudhistira", "dharmaraja",
     "ajatashatru", "ajatasatru"},
    {"draupadi", "panchali", "pancali", "yajnaseni", "parshati"},
    {"shakuni", "sakuni", "saubala"},
    {"shishupala", "sishupala", "sisupala", "chaidya", "caidya"},
    {"bhishma", "bheeshma", "bhisma", "gangaputra", "shantanava",
     "santanava"},
    {"drona", "dronacharya", "dronacarya"},
    {"balarama", "baladeva", "balabhadra"},
    {"maya", "mayasura"},
    {"cyavana", "chyavana", "cayvana"},
    {"sukanya", "saukanya", "shukanya"},
    {"saryati", "sharyati", "saryaty"},
]

_WORD_RE = {}


def fold(text):
    """ascii-fold: strip diacritics, lowercase."""
    nfd = unicodedata.normalize("NFD", text)
    return "".join(c for c in nfd if not unicodedata.combining(c)).lower()


def _word(name):
    """compiled \\b…\\b pattern per name (memoized)"""
    pat = _WORD_RE.get(name)
    if pat is None:
        pat = re.compile(rf"\b{re.escape(name)}\b")
        _WORD_RE[name] = pat
    return pat


def detected_groups(query):
    """folded groups with at least one form present in the query."""
    foldq = fold(query)
    return [g for g in ALIAS_GROUPS if any(_word(n).search(foldq) for n in g)]


def variants(query, cap=4):
    """query + sibling-name substitutions (folded), capped."""
    foldq = fold(query)
    out = [foldq]
    for g in detected_groups(query):
        present = [n for n in g if _word(n).search(foldq)]
        others = sorted(g.difference(present))[:2]
        for oth in others:
            v = foldq
            for p in present:
                v = _word(p).sub(oth, v)
            if v not in out:
                out.append(v)
    return out[:cap]


def extra_terms(query):
    """every folded form of each detected group — feeds the lexical leg."""
    terms = set()
    for g in detected_groups(query):
        terms |= g
    return terms
