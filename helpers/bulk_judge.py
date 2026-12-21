#!/usr/bin/env python3
"""Bulk LLM judge for story renders (parallel, rubric-scored, findings-first).

The slow part of a bulk judge was never the reviewing itself: it was one
subagent per file, each with a fresh session, a codebase to orient in, and a
serial queue. This script removes all three costs:

  * ONE prompt template, self-contained (rubric + evidence + output schema) --
    the judge needs no repository context, only the render.
  * CONCURRENCY: files are judged in parallel (default 4 workers).
  * FINDINGS-FIRST output: a compact JSON verdict per file (pass/fail and
    short findings), never a long prose report, so 20 stories stay cheap.
  * EVIDENCE EXCERPTS: verse cells are fetched from the store and trimmed to
    the verses the judge actually flags, not pasted whole.

Usage:
  bulk_judge.py [--parva 1] [--range 1.42.1-43] [--files f1.md f2.md]
                [--workers 4] [--model <name>] [--dry-run] [--outdir DIR]

The `opencode run` CLI path is DISABLED by default (one session per file
floods the session store); --dry-run writes the exact prompt for each file
so the harness can batch-dispatch them to max-2 subagent reviewers
(doc/procedures/story_render.md §8.2). BULK_JUDGE_ALLOW_CLI=1 re-enables.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "helpers"))
import name_aliases  # noqa: E402
import parva_io  # noqa: E402

STORIES = ROOT / "Parvas"

# Verdict cache (resume marker), mirroring story_check.py's convention:
# beside the stores in Parvas/database, keyed by (path, mtime, size, sha,
# JUDGE_VERSION, model). Only new/changed renders are re-judged; --force
# re-judges everything. The cache survives runs, unlike summary.json.
JUDGE_VERSION = "1"


def _cache_path() -> Path:
    return parva_io.SHLOKAS_DB.parent / "bulk_judge_cache.json"


def _load_cache(p: Path):
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def _key(path: Path, text: str, model: str | None):
    return {"mtime": path.stat().st_mtime_ns, "size": path.stat().st_size,
            "sha": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "ver": JUDGE_VERSION, "model": model or "(harness default)"}

RUBRIC = """You are judging ONE story render of the Mahabharata (Kumbhakonam vulgate).
Score it against this rubric; be terse and evidence-based.

1. RETELLING FIDELITY: every claim in the Story Analysis traces to the verses;
   no invented characters, events, numbers. (In CONFLICT with the provided
   evidence = fail.)
2. SYNTHESIS, NOT ECHO: the retelling argues about the block as a whole; it is
   not a paraphrase of the per-verse sections.
3. ARC COMPLETENESS: every scene beat in the Storyline appears in the arc list.
4. CHARACTER COVERAGE: every named character appears in the character studies
   (or the grouping is explained). The NAME CHECKLIST below is a floor (it is
   built from the alias registry, not exhaustive): every listed name present
   in the evidence must appear in the studies.
5. THEME EVIDENCE: each theme cites at least one verse.
6. WHAT-COMES-NEXT: points to the exact next range and filename given
   below (or says the chapter/parva ends when it is the last row).
7. VERBATIM DISCIPLINE: Devanagari blockquotes match the store cells exactly
   (differences listed in the Pipeline note are allowed).
8. RESONANCES: every resonance pair is a real store verse pair with a
   plausible similarity claim (check the pairs against the evidence list).
9. SPAN DISCIPLINE: Storyline, Story Analysis, Themes and What-comes-next
   must not quote or paraphrase verses outside the judged file's span (the
   next range is given below; importing its verses is a fail).

OUTPUT (exactly this shape, nothing else):
VERDICT: PASS or FAIL
FINDINGS: one line per problem, "<rule>: <verse or section> -- <short reason>"
(max 8 lines; "FINDINGS: none" when PASS).
Respond in English only, regardless of the language of the render or evidence.
"""


def _split_range(rng: str):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)-(?:(\d+)\.)?(?:(\d+)\.)?(\d+)$", rng)
    if not m:
        raise SystemExit(f"bad range {rng!r}; expected e.g. 1.42.1-43 or 1.42.1-43.20")
    parva, adh, v1 = int(m.group(1)), int(m.group(2)), int(m.group(3))
    end_adh = int(m.group(4)) if m.group(4) else adh
    end_v = int(m.group(6))
    return parva, adh, v1, end_adh, end_v


def files_from_range(rng: str):
    parva, adh, v1, end_adh, end_v = _split_range(rng)
    parva_dir = parva_io.PARVAS / parva_io.PARVA_MAP[parva][0].replace(" ", "_")
    out = []
    for f in sorted(parva_dir.glob("stories/*.md")):
        m = re.search(r"_(\d+)_(\d+)-(\d+)\.md$", f.name)
        if not m:
            continue
        a, s, e = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (adh <= a <= end_adh):
            continue
        lo = v1 if a == adh else 1
        hi = end_v if a == end_adh else 10 ** 9
        if s <= hi and e >= lo:
            out.append(f)
    return out


def verse_rows(parva: int, adh: int, v1: int, v2: int):
    import duckdb
    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        rows = con.execute(
            "SELECT verse, sanskrit, english FROM shlokas "
            "WHERE parva=? AND adhyaya=? AND verse BETWEEN ? AND ? ORDER BY verse",
            [parva, adh, v1, v2]).fetchall()
    finally:
        con.close()
    return rows


def file_span(path: Path):
    m = re.search(r"_(\d+)\.(\d+)_(\d+)-(\d+)\.md$", path.name) or \
        re.search(r"_(\d+)_(\d+)-(\d+)\.md$", path.name)
    if not m:
        return None
    if len(m.groups()) == 4:
        return int(m.group(2)), int(m.group(3)), int(m.group(4))
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def parva_for(path: Path, default: int) -> int:
    """Infer the parva number from a story path's parva directory, else default."""
    for part in path.parts:
        m = re.match(r"^(.+)_Parva$", part)
        if m:
            for num, names in parva_io.PARVA_MAP.items():
                if any(n.replace(" ", "_") == m.group(1) for n in names):
                    return num
    return default


def coverage_next(path: Path) -> str:
    """The COVERAGE.md row after this file's row, verbatim (rule 6 anchor)."""
    cov = path.parent / "COVERAGE.md"
    try:
        lines = cov.read_text(encoding="utf-8").splitlines()
    except OSError:
        return "(COVERAGE.md not found next to the stories)"
    for i, ln in enumerate(lines):
        if path.name in ln:
            for nxt in lines[i + 1:]:
                s = nxt.strip()
                if s.startswith("|") and "---" not in s and "Range" not in s:
                    return s
            return "(last row in COVERAGE.md — say the parva/chapter ends)"
    return "(file not listed in COVERAGE.md)"


def name_checklist(evidence: str) -> list[str]:
    """Canonical-name groups present in the evidence (alias-registry floor)."""
    out = []
    for g in name_aliases.detected_groups(evidence):
        out.append("/".join(sorted(g)))
    return out


def build_prompt(path: Path, parva: int = 1, max_evidence_chars: int = 12000) -> str:
    text = path.read_text(encoding="utf-8")
    span = file_span(path)
    evidence = []
    if span:
        adh, v1, v2 = span
        try:
            rows = verse_rows(parva, adh, v1, v2)
        except Exception:
            rows = []
        for v, sk, en in rows:
            sk = (sk or "")[:160]
            en = (en or "")[:260]
            evidence.append(f"[{parva}.{adh}.{v}] SK: {sk} | EN: {en}")
        ev = "\n".join(evidence)
        if len(ev) > max_evidence_chars:
            ev = ev[:max_evidence_chars] + "\n…(truncated)"
    else:
        ev = "(no verse span parsed from filename)"
    names = name_checklist(ev)
    name_block = ("\n".join(f"  - {n}" for n in names)
                  if names else "  (no registry names detected in the evidence)")
    return (
        RUBRIC
        + f"\nFILE: {path.name}\n"
        + f"\nNEXT COVERAGE ROW (rule 6 must match this exactly):\n{coverage_next(path)}\n"
        + f"\nNAME CHECKLIST (registry floor; each must appear in the character studies):\n{name_block}\n"
        + f"\nSTORE EVIDENCE (verse cells, trimmed):\n{ev}\n"
        + f"\nRENDER TO JUDGE:\n{text}\n"
    )


def run_llm(prompt: str, model: str | None) -> str:
    # DISABLED by default (operator ruling 2026-12-13): the `opencode run`
    # path spawns one session per file and floods the session store.
    # §8.2 default = max 2 harness subagent reviewers fed prompt batches;
    # use --dry-run to generate prompts. Re-enable only with
    # BULK_JUDGE_ALLOW_CLI=1.
    import os
    if os.environ.get("BULK_JUDGE_ALLOW_CLI") != "1":
        raise RuntimeError(
            "opencode-run judge path disabled; use --dry-run prompts with "
            "batched harness subagents (doc/procedures/story_render.md §8.2), "
            "or set BULK_JUDGE_ALLOW_CLI=1 to re-enable")
    exe = shutil.which("opencode")
    if not exe:
        raise RuntimeError("no `opencode` CLI on PATH; use --dry-run and dispatch prompts from the harness")
    cmd = [exe, "run"]
    if model:
        cmd += ["--model", model]
    p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=1800)
    if p.returncode != 0:
        raise RuntimeError(f"opencode run failed rc={p.returncode}: {p.stderr.strip()[:300]}")
    return p.stdout.strip()


def parse_verdict(out: str):
    m = re.search(r"VERDICT:\s*(PASS|FAIL)", out)
    verdict = m.group(1) if m else "?"
    findings = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("-", "FINDINGS:")) and "none" not in ln.lower()]
    return verdict, findings[:8]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parva", type=int, default=1)
    ap.add_argument("--range", dest="rng")
    ap.add_argument("--files", nargs="*")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--model")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="re-judge even files already cached with the same content key")
    ap.add_argument("--outdir", type=Path, default=Path(tempfile.gettempdir()) / "opencode" / "bulk_judge")
    a = ap.parse_args(argv)

    files = [Path(f) for f in a.files] if a.files else []
    if a.rng:
        files += files_from_range(a.rng)
    if not files:
        files = sorted((parva_io.PARVAS / parva_io.PARVA_MAP[a.parva][0].replace(" ", "_")).glob("stories/*.md"))
    files = [f if f.is_absolute() else (ROOT / f) for f in files]
    files = [f for f in files if f.exists() and file_span(f) is not None]  # drop COVERAGE.md etc.
    if not files:
        raise SystemExit("no files to judge")

    prompts = {f: build_prompt(f, parva_for(f, a.parva)) for f in files}

    if a.dry_run:
        a.outdir.mkdir(parents=True, exist_ok=True)
        for f, pr in prompts.items():
            out = a.outdir / (f.stem + ".prompt.txt")
            out.write_text(pr, encoding="utf-8")
            print(f"prompt: {out} ({len(pr)} chars)")
        return 0

    a.outdir.mkdir(parents=True, exist_ok=True)

    cache = _load_cache(_cache_path())
    to_judge = []
    cached_results = {}
    for f in files:
        ent = cache.get(f.name)
        if ent and not a.force and ent.get("key") == _key(f, prompts[f], a.model) \
                and ent.get("verdict") in ("PASS", "FAIL"):
            cached_results[f.name] = {"verdict": ent["verdict"], "findings": ent["findings"]}
            print(f"SKIP (cached) {f.name}")
        else:
            to_judge.append(f)
    print(f"judging {len(to_judge)} file(s) with {a.workers} worker(s), "
          f"{len(cached_results)} served from cache", file=sys.stderr)
    if not to_judge:
        results = cached_results
    else:
        results = dict(cached_results)

        def job(f):
            out = run_llm(prompts[f], a.model)
            (a.outdir / (f.stem + ".verdict.txt")).write_text(out, encoding="utf-8")
            return f, parse_verdict(out)

        cache_dirty = False
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            futs = {ex.submit(job, f): f for f in to_judge}
            for fut in as_completed(futs):
                f = futs[fut]
                try:
                    _, (verdict, findings) = fut.result()
                    results[f.name] = {"verdict": verdict, "findings": findings}
                    cache[f.name] = {"key": _key(f, prompts[f], a.model),
                                     "verdict": verdict, "findings": findings}
                    cache_dirty = True
                    print(f"{verdict:4s} {f.name}")
                    for ln in findings:
                        print(f"     {ln}")
                except Exception as e:  # keep the batch alive on one failure
                    results[f.name] = {"verdict": "ERR", "findings": [str(e)[:200]]}
                    print(f"ERR  {f.name}: {e}")
                if cache_dirty:
                    _cache_path().write_text(json.dumps(cache, indent=1), encoding="utf-8")
                    cache_dirty = False

    summary = a.outdir / "summary.json"
    summary.write_text(json.dumps(results, indent=1), encoding="utf-8")
    fails = [k for k, v in results.items() if v["verdict"] != "PASS"]
    print(f"\n{len(results) - len(fails)} pass, {len(fails)} fail/err of {len(results)}; summary: {summary}",
          file=sys.stderr)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
