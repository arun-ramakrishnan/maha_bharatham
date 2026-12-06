#!/usr/bin/env python3
"""Typed-key exact lookup: 1.174.4 → canonical verse row (no fuzzy search).

Mirrors the repo's company_query "typed-key EXACT lookup" principle.
"""
import re
import sys
from pathlib import Path

import duckdb

ROOT = Path("/home/arun/Research/sanathanam/Parvas/Adi_Parva")
DB = ROOT / "adi.duckdb"

KEY_RE = re.compile(r"^(?:1\.)?(\d+)\.(\d+)$")


def main():
    key = (sys.argv[1] if len(sys.argv) > 1 else "1.174.4").strip()
    m = KEY_RE.match(key)
    if not m:
        print(f"bad key {key!r}; expected e.g. 1.174.4")
        sys.exit(2)
    adh, verse = int(m.group(1)), int(m.group(2))
    db = duckdb.connect(str(DB))
    rows = db.execute(
        "SELECT adhyaya, verse, verse_end, english, sanskrit, bori_ce "
        "FROM verses WHERE adhyaya = ? AND verse = ?",
        [adh, verse],
    ).fetchall()
    if not rows:
        print(f"not in store: {key}")
        sys.exit(1)
    for a, v, vend, en, sk, bori in rows:
        print(f"[1.{a}.{v}]" + (f"–{vend}" if vend != v else ""))
        if bori:
            print(f"  BORI CE: {bori}")
        if en:
            print(f"  EN: {en}")
        if sk:
            print(f"  SK: {sk}")
    db.close()


if __name__ == "__main__":
    main()
