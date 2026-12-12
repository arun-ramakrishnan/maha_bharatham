#!/usr/bin/env python3
"""story_check: structural gate for story renders (locked template).

Every render in Parvas/<X>_Parva/stories/ must carry the full block set
locked in doc/procedures/story_render.md section 6:
  H1 + > **Chain:** line, ## Storyline, per-verse blocks
  (Translation / What happens / Word-by-word / Imagery, sound & craft /
  The human moment / Significance), then ## Story Analysis with
  continuous-prose retelling + arc by scene + character studies +
  themes + what comes next, and the short notes: Recension note,
  Pipeline note, Embedding-confirmed resonances.

Usage:
  story_check.py [--parva N]            # check all renders of the parva
  story_check.py file.md [file.md ...]  # check specific files
Exit 1 if any file fails (missing blocks listed per file).
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

VERSE_FIELDS = [
    ("Translation", r"\*\*Translation:\*\*"),
    ("WhatHappens", r"\*\*What happens:\*\*"),
    ("WordByWord", r"\*\*Word[- ]by[- ]word"),
    ("Imagery", r"\*\*Imagery, sound & craft:\*\*"),
    ("HumanMoment", r"\*\*The human moment:\*\*"),
    ("Significance", r"\*\*Significance:\*\*"),
]

BLOCKS = [
    ("H1", r"^# \S"),
    ("CHAIN", r"\*\*Chain:\*\*"),
    ("STORYLINE", r"^## Storyline\b"),
    ("SA_HEAD", r"^## Story Analysis\b"),
    ("ARC", r"arc, scene by scene|^#{2,3} Arc\b"),
    ("CHARS", r"Character studies|^#{2,3} Characters\b"),
    ("THEMES", r"^\*\*Themes:\*\*|^#{2,3} Themes\b|^\*\*Themes\*\*"),
    ("NEXT", r"What comes next"),
    ("RECENSION", r"Recension note"),
    ("PIPELINE", r"Pipeline note"),
    ("RESONANCES", r"[Rr]esonances\b"),
]

SA_RE = re.compile(r"^## Story Analysis\b", re.M)
ARC_RE = re.compile(r"arc, scene by scene|^#{2,3} Arc\b", re.M | re.I)
HEAD_RE = re.compile(r"^## 1\.\d+\.\d+ ", re.M)

# Quality floors (not just presence). Each is a (name, predicate, hint)
# applied to the Story Analysis body. Floors are deliberately at the
# measured p10 of the existing corpus (2026-12-12) so they catch thin
# blocks without punishing short chapters.
CHARS_RE = re.compile(r"(?:Character studies|^#{2,3} Characters\b)", re.M)
BEAT_RE = re.compile(r"^\d+\. \*\*|^- Beat", re.M)
# Retelling heuristic: paragraph prose, not labels. A real retelling is a
# run of prose sentences; word-by-word or bullet lists under the analysis
# heading are not. Count only non-heading, non-bullet, non-table lines
# (bold-led paragraphs count; field labels like **Translation:** do not).
PROSE_LINE = re.compile(r"^[^#>|\-\d]")
BULLET_LINE = re.compile(r"^(?:[*-]|\d+\.)\s")
FIELD_LABEL = re.compile(r"^\*\*[^*]{1,40}:\*\*\s*$")
# Sections whose content is prose or a single lead-in line rather than
# bullets: count the prose words of the section as its weight.
PROSE_SECTIONS = {"characters": 25, "themes": 15}


def retelling_words(text):
    """Words of continuous prose between the Story Analysis heading and
    the arc block (the retelling half of the combined format)."""
    m = SA_RE.search(text)
    if not m:
        return 0
    rest = text[m.end():]
    a = ARC_RE.search(rest)
    seg = rest[:a.start()] if a else rest[:3000]
    total = 0
    for ln in seg.splitlines():
        s = ln.strip()
        if not s or BULLET_LINE.match(s) or FIELD_LABEL.match(s):
            continue
        if PROSE_LINE.match(s):
            total += len(s.split())
    return total


MIN_RETELLING_WORDS = 60
MIN_ARC_BEATS = 2
MIN_CHARACTERS = 2
MIN_THEMES = 2
THEME_RE = re.compile(r"(?:^#{2,3} Themes\b|^\*\*Themes)", re.M)


def sa_body(text):
    m = SA_RE.search(text)
    return text[m.end():] if m else ""


def section_items(body, head_re, stop_re):
    """Bullet items under a section heading, up to the next heading."""
    m = head_re.search(body)
    if not m:
        return []
    rest = body[m.end():]
    n = stop_re.search(rest)
    seg = rest[:n.start()] if n else rest
    return [ln for ln in seg.splitlines()
            if ln.lstrip().startswith(("- ", "* ")) or re.match(r"^\d+\. ", ln)]


def section_weight(body, head_re, stop_re):
    """Weight of a section: bullet count, or prose-item count when the
    section is written as a lead-in paragraph or inline sentence list."""
    items = section_items(body, head_re, stop_re)
    if items:
        return len(items)
    m = head_re.search(body)
    if not m:
        return 0
    rest = body[m.end():]
    n = stop_re.search(rest)
    seg = rest[:n.start()] if n else rest
    seg = re.sub(r"^\s*\[[^\]]*\]\s*$", "", seg, flags=re.M)  # parva label line
    seg = re.sub(r"^#{2,3}.*$", "", seg, flags=re.M)
    txt = " ".join(ln.strip() for ln in seg.splitlines() if ln.strip())
    # split into sentences / semicolon clauses = items
    parts = [p for p in re.split(r"(?<=[.;])\s+", txt) if len(p.split()) >= 3]
    return len(parts)


def quality_deficits(text):
    """[{check, value, min}] for quality floors missed in the SA body."""
    body = sa_body(text)
    out = []
    rw = retelling_words(text)
    if rw < MIN_RETELLING_WORDS:
        out.append({"check": "retelling_words", "value": rw, "min": MIN_RETELLING_WORDS})
    beats = len(BEAT_RE.findall(body))
    if beats < MIN_ARC_BEATS:
        # prose-style arc ("First … Second … Third …") counts its beats
        am = ARC_RE.search(body)
        if am:
            arest = body[am.end():]
            anext = re.compile(r"^#{2,3} |^\*\*", re.M).search(arest)
            aseg = arest[:anext.start()] if anext else arest
            aseg = re.sub(r"^\s*:?\*{0,2}\s*", "", aseg)  # strip label residue " :** "
            beats = len([x for x in re.split(r"(?<=[.;])\s+|\s+→\s+", aseg)
                         if len(x.split()) >= 3])
    if beats < MIN_ARC_BEATS:
        out.append({"check": "arc_beats", "value": beats, "min": MIN_ARC_BEATS})
    stop = re.compile(r"^#{2,3} |^\*\*What comes next", re.M)
    chars = section_weight(body, CHARS_RE, stop)
    if chars < MIN_CHARACTERS:
        out.append({"check": "characters", "value": chars, "min": MIN_CHARACTERS})
    themes = section_weight(body, THEME_RE, stop)
    if themes < MIN_THEMES:
        out.append({"check": "themes", "value": themes, "min": MIN_THEMES})
    return out


def check_file(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    missing = []
    for name, pat in BLOCKS:
        if not re.search(pat, text, re.M | re.I):
            missing.append(name)
    head = "\n".join(text.splitlines()[:6])
    if "**Chain:**" not in head and "CHAIN" not in missing:
        missing.append("CHAIN")
    nverses = len(HEAD_RE.findall(text))
    field_deficit = {}
    for name, pat in VERSE_FIELDS:
        c = len(re.findall(pat, text))
        if nverses and c < nverses:
            field_deficit[name] = f"{c}/{nverses}"
    if field_deficit:
        missing.append("VERSE_FIELDS")
    if "SA_HEAD" not in missing:
        for q in quality_deficits(text):
            missing.append(f"QUALITY:{q['check']}={q['value']}<{q['min']}")
    return missing, field_deficit, nverses


# ---- incremental support -------------------------------------------------
# A render is immutable once committed, so check_file's verdict is cached
# under <git-common-dir>/story_check_cache.json keyed by (path, mtime,
# size, content sha256, CHECK_VERSION). Only new/changed files are
# re-judged; --changed limits the run to files dirty or new vs HEAD.

CHECK_VERSION = "2"  # 2: RESONANCES pattern widened beyond Embedding-* headings


def _cache_path(parva_dir: Path) -> Path:
    # Operator ruling (2026-12-12): the verdict cache lives beside the
    # stores in Parvas/database, not inside .git.
    return parva_io.SHLOKAS_DB.parent / "story_check_cache.json"


def _load_cache(p: Path):
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def _key(path: Path, text: str):
    return {"mtime": path.stat().st_mtime_ns, "size": path.stat().st_size,
            "sha": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "ver": CHECK_VERSION}


def _changed_paths(paths, parva_dir):
    """Filter to files that are new or modified vs HEAD (git status)."""
    try:
        out = subprocess.run(["git", "status", "--porcelain", "--", str(parva_dir)],
                             cwd=parva_dir, capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return paths
    dirty = set()
    for ln in out.splitlines():
        st, p = ln[:2].strip(), ln[3:].strip()
        if p.endswith(".md") and ("M" in st or "??" in st or "A" in st):
            dirty.add((parva_dir.parent.parent / p).resolve() if not p.startswith("/") else Path(p))
    return [p for p in paths if p.resolve() in dirty]


def _parse_range(s):
    """'41' | '1.41.1-20' | '1.41.1-1.42.43' → ((ch, lo), (ch, hi)).

    Forms: a bare chapter, a same-chapter verse range, or a cross-chapter
    range ``1.a.x-1.b.y`` (also ``a.x-b.y``).
    """
    m = re.match(r"^(?:\d+\.)?(\d+)(?:\.(\d+))?(?:-(?:(?:\d+\.)?(\d+)\.)?(\d+))?$", s)
    if not m:
        raise argparse.ArgumentTypeError(f"bad range {s!r} (want e.g. 1.41.1-20)")
    ch, v1, ch2, v2 = m.groups()
    ch, v1 = int(ch), int(v1 or 1)
    if v2 is None:
        return (ch, v1), (ch, 10**9)      # whole chapter
    return (ch, v1), (int(ch2) if ch2 else ch, int(v2))


def _in_range(name, rng):
    m = re.match(r"^[a-z]+_(\d+)_(\d+)_(\d+)-", name)
    if not m:
        return True
    ch, v = int(m.group(2)), int(m.group(3))
    (c1, lo), (c2, hi) = rng
    return (ch, v) >= (c1, lo) and (ch, v) <= (c2, hi)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--parva", type=int, default=1)
    ap.add_argument("--range", type=_parse_range, default=None, metavar="RANGE",
                    help="verse range inside the parva, e.g. 1.41.1-20 or 41 "
                         "(filters render files by their starting verse)")
    ap.add_argument("--changed", action="store_true",
                    help="only files new/modified vs HEAD (incremental)")
    ap.add_argument("--no-cache", action="store_true",
                    help="ignore the per-repo verdict cache")
    args = ap.parse_args()
    if args.files:
        paths = [Path(f) for f in args.files]
        parva_dir = paths[0].resolve().parent.parent if paths else Path(".")
    else:
        _short, pdir, _db = parva_io.parva_info(args.parva)
        parva_dir = pdir
        paths = sorted(p for p in (pdir / "stories").glob("*.md")
                       if p.name != "COVERAGE.md")
    if args.range:
        paths = [p for p in paths if _in_range(p.name, args.range)]
    if args.changed:
        paths = _changed_paths(paths, parva_dir)
    cache_fp = _cache_path(parva_dir)
    cache = {} if args.no_cache else _load_cache(cache_fp)
    new_cache, dirty_cache = dict(cache), False
    npass = nfail = ncached = 0
    for p in paths:
        text = p.read_text(encoding="utf-8", errors="replace")
        k = _key(p, text)
        ck = str(p.resolve())
        hit = cache.get(ck)
        if hit and hit.get("key") == k:
            missing, deficit, nv = hit["missing"], hit.get("deficit") or {}, hit["nverses"]
            ncached += 1
        else:
            missing, deficit, nv = check_file(p)
            new_cache[ck] = {"key": k, "missing": missing,
                             "deficit": deficit, "nverses": nv}
            dirty_cache = True
        if missing:
            nfail += 1
            extra = f" fields={deficit}" if deficit else ""
            print(f"FAIL {p.name} missing={missing}{extra} verses={nv}")
        else:
            npass += 1
            print(f"PASS {p.name} verses={nv}")
    if dirty_cache and not args.no_cache:
        cache_fp.parent.mkdir(parents=True, exist_ok=True)
        cache_fp.write_text(json.dumps(new_cache, indent=0))
    if ncached:
        print(f"story_check: {ncached} of {len(paths)} files served from cache")
    print(f"story_check: pass={npass} fail={nfail} of {len(paths)}")
    return 1 if nfail else 0


if __name__ == "__main__":
    sys.exit(main())
