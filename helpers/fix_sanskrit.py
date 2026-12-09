#!/usr/bin/env python3
"""Repair the `sanskrit` column of the UNIFIED verse store (shlokas.duckdb).

Implements parva_parse.md §4.5 (mechanical) + §4.6 (glyph/pattern tier).
The 2026-12-07 §4.5 repairs landed on the legacy per-parva DBs; the
2026-12-08 unified re-ingest (normalize + attach from raw OCR slices)
reintroduced the concatenated-chunk duplication. Census 2026-12-09:
19,320/27,555 rows multi-marker; 5,728 identical-chunk dup groups.

Phases (all computed in memory first; --dry-run writes nothing):
  A. clean split  — identical chunk across a consecutive same-adhyaya
     span whose markers exactly cover the rows: split at markers.
  B. consensus    — per (adhyaya, verse) segment map from all cells
     (after A); assign the unique segment where all copies agree.
  E. markerless-complete — no-marker verse-shaped cells get their
     ॥ N ॥ marker appended (OCR lost only the number).
  C. pattern tier — unambiguous OCR artifacts: stray '|', standalone
     ASCII '1', '॥I', double danda, line-break hyphenation, and the
     systematic glyph misreads बुद्द्ध->बुद्ध, श्रद्दधा->श्रद्धा,
     द्ध्रा->द्धा.
  D. reading tier — explicit (parva, adhyaya, verse, old, new) table
     below; each fix guarded on `old` being present in the cell.

Changed rows get embedding=NULL (verse vectors are bilingual
english+sanskrit — §5 embed); re-run embed_alt to refill.
Unresolved rows (conflicting segments, missing segments, orphan
tails) are listed in the report for §4.5 method-2/manual handling —
never guessed.

Usage:
  .venv/bin/python3 helpers/fix_sanskrit.py --dry-run [--report FILE]
  .venv/bin/python3 helpers/fix_sanskrit.py --apply   [--report FILE]
--apply refuses to run unless the backup exists at
Parvas/db-backup/shlokas_backup.pre-sanskrit-fix.db.
"""
import argparse
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402

DB = parva_io.SHLOKAS_DB
BACKUP = Path("/home/arun/Research/sanathanam/Parvas/db-backup/shlokas_backup.pre-sanskrit-fix.db")
MARK = re.compile(r"॥\s*([०-९]+)\s*॥")
DEV = str.maketrans("०१२३४५६७८९", "0123456789")

# Reading tier: witnessed fixes (story-render glosses / apparatus notes).
READING = [
    (1, 1, 265, "सङ्काताश्चैव", "सङ्ख्याताश्चैव"),
    (1, 1, 287, "वादशें", "वादर्शे"),
    (1, 1, 302, "नकल्कोऽध्ययनं", "न कल्कः अध्ययनं"),
    (1, 1, 302, "वेदविधिर्नकल्कः", "वेदविधिर्न कल्कः"),
    (1, 1, 302, "नकल्क- स्तान्येव", "न कल्कः तान्येव"),
]

def marks(s):
    return [int(m.group(1).translate(DEV)) for m in MARK.finditer(s or "")]

def segments(s):
    """[(marker, segment_text_incl_marker)], tail_after_last_marker."""
    out, pos = [], 0
    for m in MARK.finditer(s):
        out.append((int(m.group(1).translate(DEV)), s[pos:m.end()].strip()))
        pos = m.end()
    return out, s[pos:].strip()

PATTERN_RULES = [
    (re.compile(r"^।\s*"), ""),                               # leading orphan danda
    (re.compile(r"\|"), ""),                                  # stray pipe (OCR danda)
    (re.compile(r"(?<![०-९])\b1\b\s*"), ""),                 # standalone ASCII 1
    (re.compile(r"॥I+I*\s*"), "॥ "),                         # misread double danda
    (re.compile(r"।\s+(?=।)"), ""),                          # double-danda artifacts
    (re.compile(r"(?<=[\u0900-\u097F])-\s+(?=[\u0900-\u097F])"), ""),  # hyphenation (explicit range: [०-ॿ] literal misses)
    (re.compile(r"बुद्द्ध"), "बुद्ध"),                        # buddhi misread (468 rows)
    (re.compile(r"बु्द्ध"), "बुद्ध"),                         # buddha-variant misread
    (re.compile(r"श्रद्दधा"), "श्रद्धा"),                     # shraddha misread
    (re.compile(r"द्ध्रा"), "द्धा"),                          # shraddhasamanvitah misread
    (re.compile(r"^[0-9][0-9\s]*?(?=[\u0900-\u097F(])"), ""),  # leading ASCII digit run (page numbers)
    (re.compile(r"\s[0-9]+\s"), " "),                          # standalone ASCII digit tokens ([0-9] only: \d eats Devanagari)
    (re.compile(r"\s[0-9]+$"), ""),
    (re.compile(r"\[[^\]]*BORI[^\]]*\]"), ""),                # inline apparatus tags in prose cells
]

def pattern_fix(s):
    for rx, rep in PATTERN_RULES:
        s = rx.sub(rep, s)
    return re.sub(r"  +", " ", s).strip()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--report", type=Path, default=None)
    args = ap.parse_args()
    if args.apply == args.dry_run:
        sys.exit("pass exactly one of --dry-run / --apply")
    if args.apply and not BACKUP.is_file():
        sys.exit(f"refusing to apply: backup missing at {BACKUP}")

    lines = []
    def log(msg):
        print(msg)
        lines.append(msg)

    db = duckdb.connect(str(DB), read_only=not args.apply)
    rows = db.execute(
        "SELECT parva, adhyaya, verse, sanskrit FROM shlokas "
        "WHERE sanskrit IS NOT NULL AND sanskrit<>'' ORDER BY parva, adhyaya, verse").fetchall()
    cur = {(p, a, v): s for p, a, v, s in rows}
    new = dict(cur)  # proposed texts
    phase_of = {}

    # ---- Phase A: clean identical-chunk splits
    chunk_rows = defaultdict(list)
    for (p, a, v), s in cur.items():
        if len(marks(s)) > 1:
            chunk_rows[s].append((p, a, v))
    a_count = 0
    for s, keys in chunk_rows.items():
        ms = marks(s)
        parvas = {k[0] for k in keys}
        adhs = {k[1] for k in keys}
        if (len(parvas) == 1 and len(adhs) == 1 and len(keys) == len(ms)
                and ms == list(range(ms[0], ms[0] + len(ms)))
                and sorted(k[2] for k in keys) == ms):
            segs = dict(segments(s)[0])
            for (p, a, v) in keys:
                new[(p, a, v)] = segs[v]
                phase_of[(p, a, v)] = "A"
                a_count += 1
    log(f"phase A (clean split): {a_count} rows")

    # ---- Phase B: segment consensus on the post-A texts
    segmap = defaultdict(set)
    for (p, a, v), s in new.items():
        for mk, txt in segments(s)[0]:
            segmap[(p, a, mk)].add(txt)
    b_count = 0
    conflicts, missing = [], []
    for (p, a, v), s in list(new.items()):
        if phase_of.get((p, a, v)) == "A":
            continue
        cand = segmap.get((p, a, v), set())
        if len(cand) == 1:
            t = next(iter(cand))
            if t != s:
                new[(p, a, v)] = t
                phase_of[(p, a, v)] = "B"
                b_count += 1
        elif len(cand) > 1:
            conflicts.append((p, a, v, len(cand)))
        else:
            missing.append((p, a, v))
    log(f"phase B (consensus): {b_count} rows; conflicts={len(conflicts)} missing={len(missing)}")

    # ---- Phase E: markerless-complete cells (OCR lost only the number)
    # Verse-shaped cell (contains daṇḍa, plausible length, clean ending)
    # in a row whose verse has no segment anywhere: append ॥ N ॥.
    # Residue run 2026-12-09: 523 rows ((1,2)=288 summary verses etc.).
    dev_out = str.maketrans("0123456789", "०१२३४५६७८९")
    e_count = 0
    for (p, a, v), s in list(new.items()):
        if (p, a, v) in segmap or marks(s):
            continue
        t = s.strip()
        if 40 <= len(t) <= 220 and "।" in t and not t.endswith(("-", "।", ",")):
            new[(p, a, v)] = f"{t} ॥ {str(v).translate(dev_out)} ॥"
            phase_of[(p, a, v)] = "E"
            e_count += 1
    log(f"phase E (markerless-complete): {e_count} rows")

    # ---- Phase C: pattern tier (applies to every proposed text)
    c_count = 0
    for k, s in list(new.items()):
        t = pattern_fix(s)
        if t != s:
            new[k] = t
            phase_of.setdefault(k, "C")
            if phase_of[k] == "C":
                c_count += 1
    log(f"phase C (pattern tier): {c_count} rows (newly touched)")

    # ---- Phase D: reading tier (guarded explicit fixes)
    d_count = d_miss = 0
    for (p, a, v, old, new_s) in READING:
        s = new.get((p, a, v), "")
        if old in s:
            new[(p, a, v)] = s.replace(old, new_s)
            phase_of[(p, a, v)] = "D"
            d_count += 1
        else:
            d_miss += 1
            log(f"  reading-tier MISS (guard): {p}.{a}.{v} expects {old!r}")
    log(f"phase D (reading tier): {d_count} applied, {d_miss} guard misses")

    changed = sorted(k for k in new if new[k] != cur[k])
    log(f"total changed rows: {len(changed)} "
        f"(A-only={sum(1 for k in changed if phase_of.get(k)=='A')}, "
        f"B={sum(1 for k in changed if phase_of.get(k)=='B')}, "
        f"C={sum(1 for k in changed if phase_of.get(k)=='C')}, "
        f"D={sum(1 for k in changed if phase_of.get(k)=='D')}, "
        f"E={sum(1 for k in changed if phase_of.get(k)=='E')})")
    for k in changed[:5]:
        log(f"  sample {k}: {cur[k][:70]!r} -> {new[k][:70]!r}")
    log(f"conflicts (manual): {len(conflicts)} rows — full list in report")
    lines.append(f"conflicts_full: {conflicts}")
    log(f"missing (manual): {len(missing)} rows — full list in report")
    lines.append(f"missing_full: {missing}")

    if args.report:
        args.report.write_text("\n".join(lines) + "\n", encoding="utf-8")
        log(f"report written: {args.report}")

    if args.dry_run:
        db.close()
        log("DRY-RUN: no writes.")
        return

    db.execute("BEGIN TRANSACTION")
    for (p, a, v) in changed:
        db.execute(
            "UPDATE shlokas SET sanskrit=?, embedding=NULL "
            "WHERE parva=? AND adhyaya=? AND verse=?",
            [new[(p, a, v)], p, a, v])
    db.execute("COMMIT")
    left = db.execute(
        "SELECT count(*) FROM shlokas WHERE sanskrit IS NOT NULL AND "
        "len(regexp_extract_all(sanskrit, '॥\\s*[०-९]+\\s*॥')) > 1").fetchone()[0]
    log(f"APPLIED: {len(changed)} rows updated, embeddings nulled; "
        f"multi-marker rows remaining: {left} (conflicts+missing expected)")
    db.close()

if __name__ == "__main__":
    main()
