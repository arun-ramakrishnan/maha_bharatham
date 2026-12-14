#!/usr/bin/env python3
"""Write the grammar-audit triage record from the story_check grammar cache.

Reads Parvas/database/grammar_audit_cache.json (populated by
`helpers/story_check.py --parva 1 --grammar`) and writes
Parvas/database/grammar_audit_triage.json classifying every non-agree
token so `mismatch` can be read as "label error candidate":

  limitation            recorded parser dictionary/paradigm gap
                        (Parvas/database/grammar_audit_limitations.json)
  legacy_weak_render    file with >30% skipped (untagged) tokens — deferred
                        to the Word-by-word v3 rewrite slice
  label_edit_candidate  mismatch in a covered file — pending label review/fix

Also summarises the coverage gate (files below 90% tagged share).
"""
from __future__ import annotations

import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "Parvas" / "database"
CACHE = DB / "grammar_audit_cache.json"
LIMITATIONS = DB / "grammar_audit_limitations.json"
OUT = DB / "grammar_audit_triage.json"
STORIES = ROOT / "Parvas" / "Adi_Parva" / "stories"

LEGACY_SKIPPED_SHARE = 0.30  # >30% skipped => legacy weak-render file
LOW_COVERAGE_PCT = 90.0


def main() -> int:
    if not CACHE.exists():
        print(f"missing {CACHE}; run story_check.py --parva 1 --grammar first", file=sys.stderr)
        return 1
    cache = json.loads(CACHE.read_text(encoding="utf-8"))
    lim_data = json.loads(LIMITATIONS.read_text(encoding="utf-8")) if LIMITATIONS.exists() else {}
    lims = lim_data.get("limitations", lim_data)

    tot = Counter()
    n_files = 0
    low_cov = []
    legacy_files = []
    by_upaparvan = Counter()
    legacy_mismatch = 0
    label_by_file: dict[str, list] = {}
    label_tokens = 0
    legacy_lines = 0

    for _k, entry in cache.items():
        rep = entry["report"]
        n_files += 1
        v = rep["verdicts"]
        tot.update(v)
        scored = rep["scored_tokens"]
        skipped = v.get("skipped", 0)
        seen = scored + skipped
        cov = rep.get("coverage_pct")
        if cov is None:
            cov = round(scored / seen * 100, 1) if seen else 0.0
        name = Path(rep["file"]).name
        if seen and cov < LOW_COVERAGE_PCT:
            low_cov.append({"file": name, "coverage_pct": cov, "tagged": scored, "skipped": skipped})
        share = skipped / seen if seen else 0.0
        legacy = seen > 0 and share > LEGACY_SKIPPED_SHARE
        if legacy:
            legacy_files.append(name)
            upa = name.split("_1_")[0]
            by_upaparvan[upa] += 1
            p = STORIES / name
            if p.exists():
                legacy_lines += len(re.findall(r"^\*\*Word-by-word:\*\*", p.read_text(encoding="utf-8"), re.M))
        for ex in rep.get("mismatch_examples", []):
            item = {"token": ex["token"], "label": ex["label"], "reason": ex["reason"]}
            if legacy:
                legacy_mismatch += 1
            else:
                label_by_file.setdefault(name, []).append(item)
                label_tokens += 1

    scored = (tot.get("agree", 0) + tot.get("mismatch", 0) + tot.get("limitation", 0)
              + tot.get("lacuna", 0) + tot.get("no_parse", 0))
    parsed = tot.get("agree", 0) + tot.get("mismatch", 0) + tot.get("limitation", 0)
    seen = scored + tot.get("skipped", 0)
    out = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "sources": {"cache": str(CACHE), "limitations": str(LIMITATIONS)},
        "corpus": {
            "files": n_files,
            "scored_tokens": scored,
            "verdicts": dict(tot),
            "coverage_pct": round(scored / seen * 100, 1) if seen else 0.0,
            "agree_of_parsed_pct": round(tot.get("agree", 0) / parsed * 100, 2) if parsed else 0.0,
        },
        "coverage_gate": {
            "min_pct": LOW_COVERAGE_PCT,
            "low_coverage_files": len(low_cov),
            "files": low_cov,
        },
        "limitations": {
            "record": str(LIMITATIONS),
            "keys": len(lims),
            "tokens_covered": tot.get("limitation", 0),
            "by_category": dict(Counter(v.get("category", "?") for v in lims.values())),
        },
        "legacy_weak_render": {
            "skipped_share_threshold": LEGACY_SKIPPED_SHARE,
            "files": len(legacy_files),
            "wbw_lines": legacy_lines,
            "mismatch_tokens": legacy_mismatch,
            "by_upaparvan": dict(by_upaparvan),
            "note": "Word-by-word lines lack parseable grammar tags / carry weak-render labels; "
                    "deferred to the v3 rewrite slice, do not hand-fix.",
        },
        "label_edit_candidates": {
            "mismatch_tokens": label_tokens,
            "files": len(label_by_file),
            "by_file": label_by_file,
            "note": "Pending review in step 1 (fix label vs record further parser limitation).",
        },
    }
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(OUT)
    print(json.dumps({"corpus": out["corpus"], "limitations": out["limitations"]}, indent=1))
    print(f"coverage_gate: {len(low_cov)} files below {LOW_COVERAGE_PCT}%")
    print(f"legacy_weak_render: {len(legacy_files)} files/{legacy_lines} lines/{legacy_mismatch} mismatches")
    print(f"label_edit_candidates: {label_tokens} mismatches in {len(label_by_file)} files")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
