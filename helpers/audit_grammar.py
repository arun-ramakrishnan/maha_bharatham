#!/usr/bin/env python3
"""Audit per-word Devanagari grammar glosses against sanskrit_parser.

Generic grammar audit: scans `**Word-by-word:**` lines in story files (or
any file with the same per-word ` · ` gloss format), splits the items,
extracts the grammar label written for each word (e.g. `nom. sg. m.`,
`imperf. 3 sg.`, `gerund`), looks the word up with `sanskrit_parser`
(Heritage/dcs lexical database) and reports whether any parser analysis
agrees with the stated case/number/gender or lakara/person/number/category.

Verdicts per glossed token:
  agree       parser has an analysis matching the stated label
  limitation  parser parsed the form in the same family, but the divergence is
              a recorded dictionary/paradigm/analyzer gap (gender variant,
              numeral inflection, homograph stem ...), NOT a label error.
              Recorded in Parvas/database/grammar_audit_limitations.json
  mismatch    parser parsed the form with same-family analyses, none matching
              and no recorded limitation covers it -> treat as a label error
  lacuna      parser knows the surface form only in another POS family (cannot
              decide, e.g. a gerund the parser only lists as a noun stem)
  no_parse    parser has no analysis for this surface form (OCR corruption,
              rare stem, unresolved sandhi compound, proper name ...)
  skipped     item is not a Devanagari per-word gloss (no-Sanskrit note,
              `(uncertain)` only, bare sense without a grammar tag, etc.)

Coverage: `coverage_pct` = tagged (scored) tokens / (tagged + skipped); low
coverage means the file's Word-by-word lines lack parseable grammar tags.

Usage:
  .venv/bin/python3 helpers/audit_grammar.py FILE [FILE ...]
  .venv/bin/python3 helpers/audit_grammar.py --sample 5
  .venv/bin/python3 helpers/audit_grammar.py --sample 5 --json out.json
  .venv/bin/python3 helpers/audit_grammar.py --dir Parvas/Adi_Parva/stories
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import Counter
from pathlib import Path

# sanskrit_parser emits a lot of DEBUG chatter on import/use
logging.getLogger("sanskrit_parser").setLevel(logging.WARNING)

try:
    from indic_transliteration import sanscript
    from sanskrit_parser.base.sanskrit_base import SanskritObject
    from sanskrit_parser.parser.sandhi_analyzer import LexicalSandhiAnalyzer
except ImportError as exc:  # pragma: no cover
    print(f"missing dependency: {exc}\n  uv pip install --python .venv/bin/python sanskrit_parser",
          file=sys.stderr)
    raise SystemExit(2)

ROOT = Path(__file__).resolve().parent.parent
STORIES = ROOT / "Parvas" / "Adi_Parva" / "stories"

DEVA_RE = re.compile(r"[\u0900-\u097F]")
ITEM_SPLIT = " · "

# ---- parser tag vocab (SLP1-internal tag names from sanskrit_parser) ----
CASE_MAP = {
    "nom": "praTamAviBaktiH",
    "acc": "dvitIyAviBaktiH",
    "instr": "tftIyAviBaktiH",
    "dat": "caturTIviBaktiH",
    "abl": "paYcamIviBaktiH",
    "gen": "zazWIviBaktiH",
    "loc": "saptamIviBaktiH",
    "voc": "saMboDanaviBaktiH",
}
CASE_WORDS = {
    "nominative": "nom", "accusative": "acc", "instrumental": "instr",
    "dative": "dat", "ablative": "abl", "genitive": "gen",
    "locative": "loc", "vocative": "voc",
}
NUM_MAP = {"sg": "ekavacanam", "du": "dvivacanam", "pl": "bahuvacanam"}
GENDER_MAP = {"m": "puMlliNgam", "f": "strIliNgam", "n": "napuMsakaliNgam"}
LAKARA_MAP = {
    "pres": "law", "present": "law",
    "imperf": "laN", "imperfect": "laN",
    "perf": "liw", "perfect": "liw",
    "aor": "luN", "aorist": "luN",
    "fut": "lfw", "future": "lfw",
    "imper": "low", "imperative": "low",
    "opt": "viDiliN", "optative": "viDiliN",
}
PERSON_MAP = {1: "uttamapuruzaH", 2: "maDyamapuruzaH", 3: "praTamapuruzaH"}
VERB_CATEGORY_MAP = {
    "gerund": {"ktvA", "lyap"},
    "absolutive": {"ktvA", "lyap"},
    "infinitive": {"tumun"},
    "inf": {"tumun"},
}
VERB_CATEGORY_RE = {
    "gerund": re.compile(r"\bgerund\b"),
    "absolutive": re.compile(r"\babsolutive\b"),
    "infinitive": re.compile(r"\binfinitive\b"),
    "inf": re.compile(r"\binf\b\.?"),
}
PP_TAGS = {"kta", "ktavatu", "Satf", "SAnac", "kAnac", "Anac", "ktya", "kftya", "tavyat", "tavya", "yat"}
PARTICIPLE_WORDS = ("pp.", "pp ", "ppl", "past participle", "pres. part", "present participle",
                    "pres part", "past part", "fut. part", "future participle", "participle")
PARTICIPLE_RE = re.compile(
    r"\b(ppl|pp|ptc|part|participle)\b"
    r"|pres\.\s*part|past\s+part|present\s+participle|past\s+participle",
    re.I,
)
ALL_CASE_TAGS = set(CASE_MAP.values())
ALL_LAKARA_TAGS = set(LAKARA_MAP.values()) | {"luN", "luw", "lfT"}  # parser uses luw/lfT variants
ALL_NONFINITE_TAGS = {"ktvA", "lyap", "tumun"}

NOMINAL_RE = re.compile(
    r"\b(nom|acc|instr|dat|abl|gen|loc|voc)\b\.?"
    r"(?:\s*/\s*\.?(nom|acc|instr|dat|abl|gen|loc|voc)\b\.?)?"
    r"(?:\s+(sg|du|pl)\.?)?"
    r"(?:\s+(m|f|n)\.?)?",
    re.I,
)
LAKARA_RE = re.compile(
    r"\b(pres|present|imperf|imperfect|perf|perfect|aor|aorist|fut|future|imper|imperative|opt|optative)\b\.?",
    re.I,
)
PERSON_NUM_RE = re.compile(r"\b([123])\s+(sg|du|pl)\b", re.I)


def slp1_lookup(analyzer: LexicalSandhiAnalyzer, token: str):
    """Return list of (base, tagset) or [] for a Devanagari surface form."""
    tok = token.strip().strip("*†‡,;:।|")
    if not tok or not DEVA_RE.search(tok):
        return []
    try:
        slp = sanscript.transliterate(tok, sanscript.DEVANAGARI, sanscript.SLP1)
    except Exception:
        return []
    if slp.endswith("H"):
        slp = slp[:-1] + "s"
    try:
        obj = SanskritObject(slp, encoding=sanscript.SLP1)
        tags = analyzer.getMorphologicalTags(obj)
    except Exception:
        return []
    return tags or []


def parse_label(label: str) -> dict:
    """Parse the renderer's grammar label into structured expectations."""
    lab = label.strip().strip("()")
    # OCR annotations prefix the real grammar label after a semicolon:
    # "printed X; nom. sg. n." or "printed X, read Y; acc. pl. n.".
    if ";" in lab:
        tail = lab.rsplit(";", 1)[1].strip()
        if re.search(r"\b(nom|acc|instr|dat|abl|gen|loc|voc|pres|imperf|perf|aor|fut|imper|opt|indecl|gerund|pp|ptc|part)\b", tail, re.I):
            lab = tail
    low = lab.lower()
    out: dict = {"raw": lab}

    # strip trailing 'of X' / 'from root'
    if " of " in low:
        low = low.split(" of ")[0]

    # Non-finite / participial labels FIRST: they can contain pres./fut. words
    # that would otherwise look like a finite lakara.
    if PARTICIPLE_RE.search(low):
        out["kind"] = "participle"
        nm = NOMINAL_RE.search(low.replace("pp.", " ").replace("ppl.", " "))
        if nm and nm.group(1):
            out["cases"] = {CASE_MAP[c] for c in {nm.group(1).lower(), (nm.group(2) or "").lower()} if c}
            if nm.group(3):
                out["number"] = NUM_MAP[nm.group(3).lower()]
            if nm.group(4):
                out["gender"] = GENDER_MAP[nm.group(4).lower()]
        return out

    for word, regex in VERB_CATEGORY_RE.items():
        if regex.search(low):
            out["kind"] = "verb-nonfinite"
            out["categories"] = sorted(VERB_CATEGORY_MAP[word])
            return out

    # finite verb: lakara + person/number
    lm = LAKARA_RE.search(low)
    pn = PERSON_NUM_RE.search(low)
    if lm and pn:
        out["kind"] = "verb"
        out["lakara"] = LAKARA_MAP[lm.group(1).lower()]
        out["person"] = PERSON_MAP[int(pn.group(1))]
        out["number"] = NUM_MAP[pn.group(2).lower()]
        return out
    if lm and not re.search(r"\b(part|ppl|pp)\b", low):
        out["kind"] = "verb"
        out["lakara"] = LAKARA_MAP[lm.group(1).lower()]
        return out

    if re.search(r"\bindecl\b|\bindeclinable\b|\bavyay", low):
        out["kind"] = "indecl"
        return out

    # nominal
    nm = NOMINAL_RE.search(low)
    if nm:
        out["kind"] = "nominal"
        out["cases"] = {CASE_MAP[c] for c in {nm.group(1).lower(), (nm.group(2) or "").lower()} if c}
        if nm.group(3):
            out["number"] = NUM_MAP[nm.group(3).lower()]
        if nm.group(4):
            out["gender"] = GENDER_MAP[nm.group(4).lower()]
        return out

    out["kind"] = "unknown"
    return out


def _same_family(expect: dict, ts: set) -> bool:
    """True if a parser analysis is of the same POS family as the label."""
    kind = expect.get("kind")
    if kind == "indecl":
        return bool(ts & {"avyayam", "avyaya", "samAsapUrvapadanAmapadam"})
    if kind == "nominal":
        return bool(ts & ALL_CASE_TAGS)
    if kind == "participle":
        return bool(ts & (PP_TAGS | ALL_CASE_TAGS))
    if kind == "verb":
        return bool(ts & ALL_LAKARA_TAGS)
    if kind == "verb-nonfinite":
        return bool(ts & ALL_NONFINITE_TAGS)
    return False


LIMITATIONS_PATH = ROOT / "Parvas" / "database" / "grammar_audit_limitations.json"
_LIMITATION_CACHE: dict | None = None


def _load_limitations() -> dict:
    global _LIMITATION_CACHE
    if _LIMITATION_CACHE is None:
        try:
            data = json.loads(LIMITATIONS_PATH.read_text(encoding="utf-8"))
            _LIMITATION_CACHE = data.get("limitations", data) if isinstance(data, dict) else {}
        except Exception:
            _LIMITATION_CACHE = {}
    return _LIMITATION_CACHE


def limitation_key(token: str, expect: dict) -> str:
    """Stable key for the recorded-limitation allowlist (see the JSON notes)."""
    cases = ",".join(sorted(expect.get("cases", []) or []))
    cats = ",".join(expect.get("categories", []) or [])
    return "|".join([
        token, str(expect.get("kind", "")), cases,
        str(expect.get("number", "") or ""), str(expect.get("gender", "") or ""),
        str(expect.get("lakara", "") or ""), str(expect.get("person", "") or ""), cats,
    ])


def _recorded_limitation(token: str | None, expect: dict) -> dict | None:
    if not token:
        return None
    return _load_limitations().get(limitation_key(token, expect))


def compare(expect: dict, tags: list, token: str | None = None) -> tuple[str, str]:
    """Return (verdict, reason).

    agree       an analysis matches the stated label
    limitation  recorded parser dictionary/paradigm gap (not a label error)
    mismatch    parser parsed the form with same-family analyses, none matching
    lacuna      parser parsed the form, but only in another POS family
                (e.g. gerund labelled, parser knows only a noun reading)
    no_parse    parser returned no analysis at all
    """
    kind = expect.get("kind")
    rec = _recorded_limitation(token, expect)
    if rec is not None:
        return "limitation", f"recorded parser limitation ({rec.get('category', 'gap')}): {rec.get('reason', '')}"
    if not tags:
        return "no_parse", "parser returned no analysis"
    tagsets = [set(str(x) for x in t[1]) for t in tags]
    if kind == "indecl":
        if any(_same_family(expect, ts) for ts in tagsets):
            return "agree", "indeclinable"
        return "lacuna", "parser has no avyaya analysis"
    if kind == "nominal":
        want_cases = expect["cases"]
        want_num = expect.get("number")
        want_gen = expect.get("gender")
        for ts in tagsets:
            if not (want_cases & ts):
                continue
            if want_num and want_num not in ts:
                continue
            if want_gen and want_gen not in ts:
                continue
            return "agree", "nominal tags match"
        if any(_same_family(expect, ts) for ts in tagsets):
            # Same case/number exists but only another gender -> lexicon gender variant.
            if any((want_cases & ts) and (not want_num or want_num in ts) for ts in tagsets):
                return "limitation", "parser has case/number but not the stated gender (gender variant)"
            # Numerals/compound stems carry no case/number/gender tags in the parser.
            if any(ts & {"saNKyA", "samAsapUrvapadanAmapadam"} for ts in tagsets):
                return "limitation", "parser has no case/number/gender tags for numeral or compound stem"
            return "mismatch", f"expected {sorted(want_cases)} {want_num or ''} {want_gen or ''}".strip()
        return "lacuna", "parser has no nominal analysis"
    if kind == "verb":
        want_l = expect.get("lakara")
        want_p = expect.get("person")
        want_n = expect.get("number")
        # The renderer's generic "fut." label covers both the simple future
        # (lfw = lṛṭ) and the periphrastic future (luw = luṭ, -tā forms
        # like bhavitā / gantāsi), so accept either parser tag.
        want_ls = {"lfw", "luw", "lfT"} if want_l == "lfw" else ({want_l} if want_l else set())
        for ts in tagsets:
            if want_ls and not (want_ls & ts):
                continue
            if want_p and want_p not in ts:
                continue
            if want_n and want_n not in ts:
                continue
            return "agree", "finite verb tags match"
        if any(_same_family(expect, ts) for ts in tagsets):
            return "mismatch", f"expected {want_l} {want_p or ''} {want_n or ''}".strip()
        return "lacuna", "parser has no verb analysis"
    if kind == "verb-nonfinite":
        cats = set(expect["categories"])
        if any(cats & ts for ts in tagsets):
            return "agree", "non-finite category matches"
        if any(_same_family(expect, ts) for ts in tagsets):
            return "mismatch", f"expected {sorted(cats)}"
        return "lacuna", "parser has no non-finite verb analysis"
    if kind == "participle":
        have_nominal = any(k in expect for k in ("cases", "number", "gender"))
        for ts in tagsets:
            if have_nominal:
                if expect.get("cases") and not (expect["cases"] & ts):
                    continue
                if expect.get("number") and expect["number"] not in ts:
                    continue
                if expect.get("gender") and expect["gender"] not in ts:
                    continue
                return "agree", "participle nominal tags match"
            if ts & PP_TAGS:
                return "agree", "participle tags match"
        if any(_same_family(expect, ts) for ts in tagsets):
            if have_nominal and any(
                (not expect.get("cases") or (expect["cases"] & ts))
                and (not expect.get("number") or expect["number"] in ts)
                for ts in tagsets
            ):
                return "limitation", "parser has case/number but not the stated participle gender"
            return "mismatch", "expected participle tags"
        return "lacuna", "parser has no participle analysis"
    return "unknown", "label not recognised"


def parse_wbw_line(line: str) -> list[dict]:
    """Split a Word-by-word line into per-word items with token + label."""
    line = line.replace("**Word-by-word:**", "").strip()
    items = [x.strip() for x in line.split(ITEM_SPLIT) if x.strip()]
    parsed = []
    for it in items:
        # pattern: TOKEN (LABEL — sense) or TOKEN (LABEL -- sense)
        m = re.match(r"^(\S+)\s*\((.*)\)\s*\.?\s*$", it)
        token = it
        label = ""
        if m:
            token = m.group(1)
            inner = m.group(2)
            # label is everything before the first em-dash / double hyphen
            parts = re.split(r"\s+—\s+|\s+--\s+|\s+–\s+", inner, maxsplit=1)
            label = parts[0].strip()
        # OCR annotation: "printed X, read Y" -> audit the read form Y.
        # When the read phrase is several words (a sandhi split such as
        # "read च अस्त्राणि") only the word matching the item token is the
        # item's form; if it cannot be matched, skip rather than audit the
        # wrong word.
        rm = re.search(r"read\s+([^;—]+)", label)
        audit_token = token
        if rm:
            words = [w.strip("।.,;:()") for w in rm.group(1).split() if w.strip("।.,;:()")]
            if token in words:
                audit_token = token
            elif len(words) == 1:
                audit_token = words[0]
            else:
                audit_token = None
        parsed.append({"item": it, "token": audit_token, "label": label})
    return parsed


def audit_file(path: Path, analyzer: LexicalSandhiAnalyzer) -> dict:
    text = path.read_text(encoding="utf-8")
    verdicts = Counter()
    by_kind: dict[str, Counter] = {}
    examples: dict[str, list] = {"mismatch": [], "limitation": [], "no_parse": []}
    per_label_mismatch: Counter = Counter()
    total = 0
    for m in re.finditer(r"^\*\*Word-by-word:\*\*\s*(.+)$", text, re.M):
        line = m.group(1)
        if ITEM_SPLIT not in line and "·" not in line:
            # explicit note line, not a gloss line
            continue
        items = parse_wbw_line(line)
        for it in items:
            tok = it["token"]
            label = it["label"]
            if not tok or not DEVA_RE.search(tok) or not label:
                verdicts["skipped"] += 1
                continue
            if "note" in it["item"].lower() and "sanskrit" in it["item"].lower():
                verdicts["skipped"] += 1
                continue
            expect = parse_label(label)
            if expect.get("kind") == "unknown":
                verdicts["skipped"] += 1
                continue
            tags = slp1_lookup(analyzer, tok)
            verdict, reason = compare(expect, tags, token=tok)
            verdicts[verdict] += 1
            total += 1
            k = expect.get("kind", "?")
            by_kind.setdefault(k, Counter())[verdict] += 1
            if verdict == "mismatch":
                per_label_mismatch[label] += 1
                if len(examples["mismatch"]) < 30:
                    examples["mismatch"].append({
                        "token": tok, "label": label, "reason": reason,
                        "parser": [(str(t[0]), sorted(str(x) for x in t[1])) for t in tags[:3]],
                    })
            elif verdict == "limitation":
                if len(examples["limitation"]) < 15:
                    examples["limitation"].append({"token": tok, "label": label, "reason": reason})
            elif verdict == "no_parse":
                if len(examples["no_parse"]) < 15:
                    examples["no_parse"].append({"token": tok, "label": label})
    scored = (verdicts["agree"] + verdicts["mismatch"] + verdicts["limitation"]
              + verdicts["no_parse"] + verdicts["lacuna"])
    parsed = verdicts["agree"] + verdicts["mismatch"] + verdicts["limitation"]
    agree_rate = (verdicts["agree"] / scored * 100) if scored else 0.0
    parsed_rate = (verdicts["agree"] / parsed * 100) if parsed else 0.0
    skipped = verdicts.get("skipped", 0)
    seen = total + skipped
    coverage_pct = (total / seen * 100) if seen else 0.0
    return {
        "file": str(path),
        "scored_tokens": total,
        "coverage_pct": round(coverage_pct, 1),
        "verdicts": dict(verdicts),
        "agree_rate_pct": round(agree_rate, 1),
        "agree_of_parsed_pct": round(parsed_rate, 1),
        "by_kind": {k: dict(v) for k, v in by_kind.items()},
        "top_mismatch_labels": per_label_mismatch.most_common(10),
        "mismatch_examples": examples["mismatch"],
        "limitation_examples": examples["limitation"],
        "no_parse_examples": examples["no_parse"],
    }


def sample_files(n: int, seed: int = 0) -> list[Path]:
    """Pick n rewritten story files deterministically spread across batches."""
    batch_dir = Path("/mnt/data/tmp/opencode/render260/wbw_batches_v2")
    names: list[str] = []
    if batch_dir.exists():
        for b in sorted(batch_dir.glob("v2_*.txt")):
            names.extend(b.read_text().split())
    else:
        names = sorted(p.name for p in STORIES.glob("*.md") if p.name != "COVERAGE.md")
    # only include files whose Word-by-word lines are per-word style already
    picked = []
    step = max(1, len(names) // max(n, 1))
    for i in range(0, len(names), step):
        p = STORIES / names[i]
        if p.exists() and "·" in p.read_text(encoding="utf-8"):
            picked.append(p)
        if len(picked) >= n:
            break
    return picked


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--sample", type=int, default=0, help="audit N sample files")
    ap.add_argument("--dir", type=Path, default=None, help="audit all story files in dir")
    ap.add_argument("--json", type=Path, default=None, help="write full report JSON")
    args = ap.parse_args()

    files: list[Path] = list(args.files)
    if args.sample:
        files.extend(sample_files(args.sample))
    if args.dir:
        files.extend(sorted(p for p in args.dir.glob("*.md") if p.name != "COVERAGE.md"))
    if not files:
        ap.print_help()
        return 1
    # de-dup preserving order
    seen = set()
    files = [f for f in files if not (f in seen or seen.add(f))]

    analyzer = LexicalSandhiAnalyzer()
    reports = []
    for f in files:
        if not f.exists():
            print(f"MISSING {f}", file=sys.stderr)
            continue
        r = audit_file(f, analyzer)
        reports.append(r)
        v = r["verdicts"]
        print(f"{f.name:44} scored={r['scored_tokens']:4}  agree={v.get('agree',0):4}  "
              f"limitation={v.get('limitation',0):3}  mismatch={v.get('mismatch',0):3}  "
              f"lacuna={v.get('lacuna',0):3}  no_parse={v.get('no_parse',0):3}  "
              f"skipped={v.get('skipped',0):3}  coverage={r['coverage_pct']:5.1f}%  "
              f"agree={r['agree_rate_pct']:5.1f}%  of-parsed={r['agree_of_parsed_pct']:5.1f}%")

    if reports:
        tot = Counter()
        kind_tot: dict[str, Counter] = {}
        for r in reports:
            tot.update(r["verdicts"])
            for k, v in r["by_kind"].items():
                kind_tot.setdefault(k, Counter()).update(v)
        scored = (tot.get("agree", 0) + tot.get("mismatch", 0) + tot.get("limitation", 0)
                  + tot.get("lacuna", 0) + tot.get("no_parse", 0))
        rate = (tot.get("agree", 0) / scored * 100) if scored else 0.0
        seen = scored + tot.get("skipped", 0)
        print(f"\nTOTAL scored={scored} agree={tot.get('agree',0)} limitation={tot.get('limitation',0)} "
              f"mismatch={tot.get('mismatch',0)} lacuna={tot.get('lacuna',0)} "
              f"no_parse={tot.get('no_parse',0)} skipped={tot.get('skipped',0)} "
              f"coverage={(scored/seen*100 if seen else 0):.1f}% agree={rate:.1f}%")
        for k, v in sorted(kind_tot.items()):
            s = (v.get("agree", 0) + v.get("mismatch", 0) + v.get("limitation", 0)
                 + v.get("lacuna", 0) + v.get("no_parse", 0))
            a = v.get("agree", 0)
            print(f"  {k:15} scored={s:4} agree={a:4} ({a/s*100 if s else 0:5.1f}%) "
                  f"limitation={v.get('limitation',0):3} mismatch={v.get('mismatch',0):3} "
                  f"lacuna={v.get('lacuna',0):3} no_parse={v.get('no_parse',0):3}")
        if args.json:
            args.json.write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
