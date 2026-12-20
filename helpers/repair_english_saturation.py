#!/usr/bin/env python3
"""Repair saturated/truncated English cells from the pdf_pipeline md.

A store English body that is a strict prefix of the joined md translation is
the Vana saturation defect (see ingest_english_fidelity proposal S3). This
tool is conservative and prefix-only:

  - dry-run by default; --apply updates in one transaction
  - only rows where md is longer by > 10 chars and starts with the store body
  - multi-verse cells (more than one **[P.A.V]** marker) are skipped
  - keeps the existing **[P.A.V]** key prefix
  - regenerates english_folded and NULLs the row embedding for re-embed
  - writes a JSON report with every touched key and length

Usage:
  .venv/bin/python3 helpers/repair_english_saturation.py --parva 3
  .venv/bin/python3 helpers/repair_english_saturation.py --parva 3 --apply \
      --report doc/improvements/store/store_english_saturation_repair_20261220.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ingest_check
import name_aliases
import parva_io

_KEY = re.compile(r"^\s*(?:_†_\s*)*\*\*\[\d+\.\d+\.\d+\]\*\*\s*")
_KEY_MARK = re.compile(r"\*\*\[\d+\.\d+\.\d+\]")
_TOL = 0


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())


def _key_prefix(old: str, p: int, a: int, v: int) -> str:
    m = _KEY.match(old or "")
    if m:
        return old[: m.end()]
    return f"**[{p}.{a}.{v}]** "


def plan_repairs(rows, md: dict[tuple[int, int], str]):
    """rows = (parva, adhyaya, verse, english, sanskrit) -> (updates, skipped).

    updates: (parva, adhyaya, verse, new_english)
    skipped: (key, reason)
    """
    updates = []
    skipped = []
    for p, a, v, en, _sk in rows:
        full = md.get((a, v))
        if full is None:
            skipped.append((f"{p}.{a}.{v}", "missing_md"))
            continue
        if len(_KEY_MARK.findall(en or "")) > 1:
            skipped.append((f"{p}.{a}.{v}", "multi_marker"))
            continue
        sb = ingest_check.store_english_body(en)
        mb = ingest_check.clean_md_english(full)
        if not sb or not mb.startswith(sb) or len(mb) <= len(sb) + _TOL:
            skipped.append((f"{p}.{a}.{v}", "not_prefix"))
            continue
        updates.append((p, a, v, _key_prefix(en, p, a, v) + mb))
    return updates, skipped


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--parva", type=int, required=True)
    ap.add_argument("--apply", action="store_true", help="write the repair")
    ap.add_argument("--report", type=Path, help="JSON report path")
    args = ap.parse_args(argv)

    md = ingest_check.md_english(args.parva)
    con = duckdb.connect(str(parva_io.SHLOKAS_DB))
    try:
        rows = con.execute(
            "SELECT parva, adhyaya, verse, english, sanskrit FROM shlokas "
            "WHERE parva=? ORDER BY adhyaya, verse",
            [args.parva],
        ).fetchall()
        updates, skipped = plan_repairs(rows, md)
        print(
            f"parva {args.parva}: rows={len(rows)} md={len(md)} "
            f"repairs={len(updates)} skipped={len(skipped)}"
        )
        reasons: dict[str, int] = {}
        for _k, why in skipped:
            reasons[why] = reasons.get(why, 0) + 1
        print("  skipped by reason: " + ", ".join(
            f"{k}={v}" for k, v in sorted(reasons.items())))
        for p, a, v, new in updates[:5]:
            old = next(r[3] for r in rows if (r[0], r[1], r[2]) == (p, a, v))
            print(f"  sample {p}.{a}.{v}: {len(ingest_check.store_english_body(old))} "
                  f"-> {len(ingest_check.store_english_body(new))} chars")
        if not args.apply:
            print("dry-run: no writes (use --apply)")
            return 0
        con.execute("BEGIN")
        con.executemany(
            "UPDATE shlokas SET english=?, english_folded=?, embedding=NULL "
            "WHERE parva=? AND adhyaya=? AND verse=?",
            [
                (new, name_aliases.fold(new), p, a, v)
                for p, a, v, new in updates
            ],
        )
        con.execute("COMMIT")
        con.execute("CHECKPOINT")
        print(f"applied {len(updates)} repair(s); embeddings NULLed")
    finally:
        con.close()

    if args.report:
        report = {
            "date": dt.date.today().isoformat(),
            "parva": args.parva,
            "rows": len(rows),
            "md_verses": len(md),
            "repairs": len(updates),
            "skipped": len(skipped),
            "skipped_by_reason": reasons,
            "updated": [
                {
                    "key": f"{p}.{a}.{v}",
                    "old_len": len(ingest_check.store_english_body(old)),
                    "new_len": len(ingest_check.store_english_body(new)),
                }
                for p, a, v, new in updates
                for old in [next(r[3] for r in rows if (r[0], r[1], r[2]) == (p, a, v))]
            ],
        }
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        print(f"report: {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
