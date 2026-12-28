#!/usr/bin/env python3
"""story_nav: idempotent reading-chain nav for the story renders on disk.

Inserts a `> **Chain:**` line under each render's H1 linking prev/next
renders in COVERAGE.md order, so files read independently still show
where they sit in the sequential backfill. Also wires the contract into
future renders (see doc/procedures/story_render.md).

Scans every Parvas/*/stories/ that carries a COVERAGE.md (Adi, Sabha,
…), not just Adi. --check verifies not only that a Chain line exists
but that its links are RIGHT: the « previous-file label+target, the
bold center range, the » next-file label+target (when present) and the
thread label must all match the COVERAGE order. A missing » link on a
file that now has successors is reported as stale (fix: --apply
--force regenerates every Chain line to the canonical form).

Usage:
  story_nav.py --check [--parva N]            # missing + wrong-content chains
  story_nav.py --apply [--parva N]            # insert missing Chain lines (idempotent)
  story_nav.py --apply --force [--parva N]    # regenerate all Chain lines
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

ROOT = parva_io.ROOT

THREADS = {
    "anukramanika": "Anukramaṇikāparva",
    "parvasangraha": "Parvasaṅgrahaparva",
    "poushya": "Pauṣyaparva",
    "pauloma": "Paulomaparva",
    "astika": "Āstīkaparva",
    "sambhava": "Saṃbhavaparva",
    "araneyaparva": "Āraṇeyaparva",
    "draupadiharanaparva": "Draupadīharaṇaparva",
    "ghosayatratparva": "Ghoṣayātrāparva",
    "kundalaharanaparva": "Kuṇḍalāharaṇaparva",
    "mrgasvapnodabhavaparva": "Mṛgasvapnodbhavaparva",
    "ramopakhyanaparva": "Rāmopākhyānaparva",
    "vrihidraunikaparva": "Vrīhidrauṇikaparva",
    "senodyogaparva": "Senodyogaparva",
    "sanjayayanaparva": "Sañjayayānaparva",
    "prajagaraparva": "Prajāgaraparva",
    "sanatsujataparva": "Sanatsujātaparva",
    "yanasandhiparva": "Yānasandhiparva",
    "bhagavadyanaparva": "Bhagavadyānaparva",
    "sainyaniryapanaparva": "Sainyaniryāṇaparva",
    "ulukadutagamanaparva": "Ulūkadūtāgamanaparva",
    "rathatirathasankhyanaparva": "Rathātirathasaṅkhyānaparva",
    "ambopakhyanaparva": "Ambopākhyānaparva",
}

ROW_RE = re.compile(r"^\|\s*([0-9.]+[-–][0-9.]+)\s*\|\s*[✅⏳⚠️]\s*\|\s*(\S+\.md)\s*\|$")
LINK_RE = re.compile(r"\[(«|»)\s*([0-9.]+[-–][0-9.]+)\]\((\S+\.md)\)")
CENTER_RE = re.compile(r"(?:^|· )\*\*([0-9.]+[-–][0-9.]+)\*\*")
THREAD_RE = re.compile(r"thread:\s*(.+)$")

PARVA_DIRS = sorted(p.parent.parent for p in ROOT.glob("Parvas/*/stories/COVERAGE.md"))


def thread_for(fname: str) -> str:
    prefix = fname.split("_", 1)[0]
    if prefix in THREADS:
        return THREADS[prefix]
    if prefix.endswith("parva"):
        return prefix[:1].upper() + prefix[1:]
    return prefix.title() + "parva"


def coverage_order(coverage: Path, stories: Path):
    """[(range, filename)] in COVERAGE.md order — done renders only (⏳
    pending rows have no file and must not become dead nav links)."""
    rows = []
    for line in coverage.read_text().splitlines():
        m = ROW_RE.match(line)
        if m and (stories / m.group(2)).exists():
            rows.append((m.group(1), m.group(2)))
    return rows


def chain_line(idx, rows, fname):
    rng, _ = rows[idx]
    parts = []
    if idx > 0:
        prng, pfile = rows[idx - 1]
        parts.append(f"[« {prng}]({pfile})")
    parts.append(f"**{rng}**")
    if idx < len(rows) - 1:
        nrng, nfile = rows[idx + 1]
        parts.append(f"[{nrng} »]({nfile})")
    parts.append(f"thread: {thread_for(fname)}")
    return "> **Chain:** " + " · ".join(parts) + "\n"


def verify_chain(stored: str, expected: str):
    """Compare a stored Chain line against the canonical one. Returns a
    list of human-readable problems ('' if equivalent)."""
    problems = []
    body = stored.strip()
    for pre in ("> **Chain:**", "**Chain:**"):
        if body.startswith(pre):
            body = body[len(pre):].strip()
            break
    exp = expected.strip()
    for pre in ("> **Chain:**", "**Chain:**"):
        if exp.startswith(pre):
            exp = exp[len(pre):].strip()
            break

    links = {m.group(1): m.group(0) for m in LINK_RE.finditer(exp)}
    got_links = {m.group(1): m.group(0) for m in LINK_RE.finditer(body)}
    if ("«" in links) != ("«" in got_links):
        problems.append("« link missing")
    elif "«" in links and links["«"] != got_links["«"]:
        problems.append(f"« link is {got_links['«']!r}, expected {links['«']!r}")

    exp_c = CENTER_RE.search(exp)
    got_c = CENTER_RE.search(body)
    if not got_c:
        problems.append("no bold center range")
    elif exp_c and got_c.group(1) != exp_c.group(1):
        problems.append(f"center is {got_c.group(1)!r}, expected {exp_c.group(1)!r}")

    if ("»" in links) != ("»" in got_links):
        problems.append("» link missing (stale chain — run --apply --force)")
    elif "»" in links and links["»"] != got_links["»"]:
        problems.append(f"» link is {got_links['»']!r}, expected {links['»']!r}")

    exp_t = THREAD_RE.search(exp)
    got_t = THREAD_RE.search(body)
    if not got_t:
        problems.append("no thread label")
    elif exp_t and got_t.group(1).strip() != exp_t.group(1).strip():
        problems.append(f"thread is {got_t.group(1).strip()!r}, expected {exp_t.group(1).strip()!r}")
    return problems


def find_chain(lines, h1_idx):
    for j in range(h1_idx + 1, min(h1_idx + 4, len(lines))):
        if "**Chain:**" in lines[j]:
            return j
    return None


def locate_h1(lines):
    body_start = 0
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() == "---":
                body_start = j + 1
                break
    h1_idx = body_start
    while h1_idx < len(lines) and not lines[h1_idx].startswith("# "):
        h1_idx += 1
    return h1_idx


def process(apply, force=False, parva=None):
    """Returns (missing, wrong, added) where wrong is [(fname, [problems])]."""
    missing, wrong, added = [], [], 0
    for parva_dir in PARVA_DIRS:
        stories = parva_dir / "stories"
        coverage = stories / "COVERAGE.md"
        rows = coverage_order(coverage, stories)
        for idx, (rng, fname) in enumerate(rows):
            if parva is not None and not rng.startswith(f"{parva}."):
                continue
            path = stories / fname
            lines = path.read_text().splitlines(keepends=True)
            h1_idx = locate_h1(lines)
            chain_idx = find_chain(lines, h1_idx)
            expected = chain_line(idx, rows, fname)
            if chain_idx is None:
                missing.append(fname)
                if apply:
                    insert = h1_idx + 1
                    if insert < len(lines) and lines[insert].strip() == "":
                        lines[insert] = "\n" + expected
                    else:
                        lines.insert(insert, "\n" + expected)
                    path.write_text("".join(lines))
                    added += 1
                continue
            if force and apply:
                lines[chain_idx] = expected
                path.write_text("".join(lines))
                added += 1
                continue
            problems = verify_chain(lines[chain_idx], expected)
            if problems:
                wrong.append((fname, problems))
    return missing, wrong, added


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--force", action="store_true", help="regenerate existing Chain lines")
    ap.add_argument("--parva", type=int, default=None, help="restrict to one parva (e.g. --parva 2)")
    args = ap.parse_args()
    if not (args.check or args.apply):
        ap.print_help()
        return 2
    missing, wrong, added = process(args.apply, force=args.force, parva=args.parva)
    if args.apply:
        print(f"chain lines written: {added}")
        missing, wrong, _ = process(False, parva=args.parva)  # recheck after apply
    print(f"renders missing Chain: {len(missing)}{'' if not missing else ' → ' + ', '.join(missing[:5]) + (' …' if len(missing) > 5 else '')}")
    print(f"chains with wrong links: {len(wrong)}")
    for fname, problems in wrong[:8]:
        print(f"  {fname}: {'; '.join(problems)}")
    if len(wrong) > 8:
        print(f"  … and {len(wrong) - 8} more")
    return 0 if not (missing or wrong) else 1


if __name__ == "__main__":
    sys.exit(main())
