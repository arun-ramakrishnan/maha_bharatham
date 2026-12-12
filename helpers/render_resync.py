#!/usr/bin/env python3
"""Render blockquote audit + resync (verbatim doctrine).

audit(parva)  -> (exact, drifted) blockquote counts: every `## <p>.<a>.<v>`
                 section's Devanagari blockquote group is compared to the
                 store sanskrit cell after ॥ न ॥ marker trim.
main --apply  -> rewrite every drifted group to the store cell verbatim
                 (marker included, per the locked template). Default (no
                 --apply) prints the drift report only.

Used by the `story` leg of helpers/fresh.py (composite freshness gate v2).
"""
import argparse
import re
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

HEAD = re.compile(r"^## (\d+)\.(\d+)\.(\d+)\b")
QUOTE = re.compile(r"^>\s*([^\s*].*)$")
MARK = re.compile(r"\s*॥\s*[०-९0-9]+\s*॥\s*$")


def _cells(parva: int) -> dict:
    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        return {(p, a, v): s for p, a, v, s in con.execute(
            "SELECT parva, adhyaya, verse, sanskrit FROM shlokas WHERE parva=?", [parva]).fetchall()}
    finally:
        con.close()


def _story_dir(parva: int) -> Path:
    return parva_io.PARVAS / parva_io.PARVA_MAP[parva][0].replace(" ", "_") / "stories"


def audit(parva: int):
    """(exact, drifted) over every render file; drift entries printed."""
    cells = _cells(parva)
    exact = drift = 0
    drifted_files = {}
    examples = []
    for md in sorted(_story_dir(parva).glob("*.md")):
        if md.name == "COVERAGE.md":
            continue
        lines = md.read_text().splitlines()
        i = 0
        while i < len(lines):
            m = HEAD.match(lines[i])
            if m:
                key = (parva, int(m.group(2)), int(m.group(3)))
                j = i + 1
                while j < len(lines) and not lines[j].startswith("> **") and not HEAD.match(lines[j]):
                    qm = QUOTE.match(lines[j])
                    if qm:
                        q = MARK.sub("", qm.group(1).strip()).strip()
                        store = MARK.sub("", (cells.get(key) or "").strip()).strip()
                        if store:
                            if q == store:
                                exact += 1
                            else:
                                drift += 1
                                drifted_files[md.name] = drifted_files.get(md.name, 0) + 1
                                if len(examples) < 10:
                                    examples.append((md.name, key, q, store))
                        break
                    j += 1
            i += 1
    for name, key, q, s in examples:
        print(f"--- {name} {key[1]}.{key[2]}")
        print(f"  render: {q[:100]}")
        print(f"  store : {s[:100]}")
    return exact, drift, drifted_files


def resync(parva: int):
    """Rewrite drifted blockquote groups to store-verbatim; returns rewrites."""
    cells = _cells(parva)
    total = 0
    per_file = {}
    for md in sorted(_story_dir(parva).glob("*.md")):
        if md.name == "COVERAGE.md":
            continue
        lines = md.read_text().splitlines()
        out = []
        i = 0
        n_re = 0
        while i < len(lines):
            m = HEAD.match(lines[i])
            out.append(lines[i])
            if m:
                key = (parva, int(m.group(2)), int(m.group(3)))
                i += 1
                while i < len(lines) and not lines[i].startswith("> **") and not HEAD.match(lines[i]):
                    if lines[i].startswith("> ") and not lines[i].startswith("> **"):
                        j = i
                        grp = []
                        while j < len(lines) and lines[j].startswith("> ") and not lines[j].startswith("> **"):
                            grp.append(lines[j])
                            j += 1
                        joined = MARK.sub("", " ".join(g[2:].strip() for g in grp)).strip()
                        store = (cells.get(key) or "").strip()
                        if store and joined != MARK.sub("", store).strip():
                            out.append("> " + store)
                            n_re += 1
                        else:
                            out.extend(grp)
                        i = j
                        continue
                    out.append(lines[i])
                    i += 1
                continue
            i += 1
        if n_re:
            md.write_text("\n".join(out) + "\n")
            per_file[md.name] = n_re
            total += n_re
    return total, per_file


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parva", type=int, default=1)
    ap.add_argument("--apply", action="store_true", help="rewrite drifted blockquotes to store-verbatim")
    a = ap.parse_args()
    if a.apply:
        total, per_file = resync(a.parva)
        print(f"rewrote {total} blockquote groups in {len(per_file)} files")
        for name, n in sorted(per_file.items(), key=lambda kv: -kv[1]):
            print(f"  {name}: {n}")
        exact, drift, _ = audit(a.parva)
        print(f"post-apply: exact={exact} drift={drift}")
        return 1 if drift else 0
    exact, drift, files = audit(a.parva)
    print(f"blockquotes exact-match: {exact}, drifted: {drift}")
    print(f"files with drift: {len(files)} of audited")
    for name, n in sorted(files.items(), key=lambda kv: -kv[1]):
        print(f"  {name}: {n}")
    return 1 if drift else 0


if __name__ == "__main__":
    sys.exit(main())
