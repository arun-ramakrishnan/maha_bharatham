#!/usr/bin/env python3
"""Repair shlokas.english from the md spreads (truncation-bug fix).

The ingestion sliced each verse's translation to its first printed line
(~125 chars; 10,830/10,961 Adi verses < 200 chars). The md spreads carry
the full text. This script re-slices store english from the md for BOTH
parvas, in ONE transaction, with guards:

- new text never shorter than old (minus 10 tolerance) — else row skipped;
- rows absent from the md are left untouched and reported;
- store convention kept: '**[p.a.v] **' prefix prepended (matches old rows).

Run ONCE. Verification report printed at the end.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import parva_io  # noqa: E402
from render_extract import parse_md  # noqa: E402

import duckdb  # noqa: E402

_PREFIX = re.compile(r"^\*\*\[\d+\.\d+\.\d+\]\*\* ?")
_COLOPHON = re.compile(r"\*\*_Thus ends .*$")
_TOLERANCE = 10


def main() -> int:
    en: dict[tuple[int, tuple[int, int]], str] = {}
    for parva in parva_io.PARVA_MAP:
        for (a, v), text in parse_md(parva).items():
            en[(parva, a, v)] = text

    con = duckdb.connect(str(parva_io.SHLOKAS_DB))
    rows = con.execute(
        "SELECT parva, adhyaya, verse, english FROM shlokas ORDER BY parva, adhyaya, verse"
    ).fetchall()
    print(f"store rows: {len(rows)}  md keys: {len(en)}")

    updates, skipped_shorter, absent_md = [], [], []
    for p, a, v, old in rows:
        md = en.get((p, a, v))
        if md is None:
            absent_md.append((p, a, v))
            continue
        new = f"**[{p}.{a}.{v}]** " + md
        old_body = _COLOPHON.sub("", _PREFIX.sub("", (old or "").strip()))
        if len(new) < len(old_body) - _TOLERANCE:
            skipped_shorter.append((p, a, v, len(old_body), len(new)))
            continue
        if new != (old or "").strip():
            updates.append((new, p, a, v))

    print(f"updates: {len(updates)}  skipped(new shorter): {len(skipped_shorter)}  "
          f"absent-in-md: {len(absent_md)}")
    for p, a, v, lo, ln in skipped_shorter[:10]:
        print(f"  SHORT {p}.{a}.{v}: old {lo} -> new {ln}")
    if absent_md:
        print(f"  absent sample: {absent_md[:10]}")

    con.execute("BEGIN")
    for new, p, a, v in updates:
        con.execute(
            "UPDATE shlokas SET english=? WHERE parva=? AND adhyaya=? AND verse=?",
            [new, p, a, v],
        )
    con.execute("COMMIT")

    # verification
    lens = con.execute(
        "SELECT parva, min(length(english)), max(length(english)), "
        "avg(length(english))::int, count(*) FROM shlokas GROUP BY parva ORDER BY parva"
    ).fetchall()
    print("\nlength histogram after fix (parva, min, max, avg, count):")
    for r in lens:
        print(f"  parva {r[0]}: min={r[1]} max={r[2]} avg={r[3]} n={r[4]}")
    n_short = con.execute("SELECT count(*) FROM shlokas WHERE length(english) < 200").fetchone()[0]
    tot = con.execute("SELECT count(*) FROM shlokas").fetchone()[0]
    print(f"verses with EN < 200 chars after fix: {n_short}/{tot}")
    spot = con.execute(
        "SELECT english FROM shlokas WHERE parva=1 AND adhyaya=7 AND verse=1"
    ).fetchone()[0]
    print("spot-check 1.7.1:", spot[:160])
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
