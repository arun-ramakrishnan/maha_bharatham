#!/usr/bin/env python3
"""Composite freshness gate over all eight freshness legs.

`make search-fresh` runs `fresh.py --check` (exit 1 if any leg is stale);
`make search-fresh APPLY=1` converges every leg that has a mechanical
rebuild.  Legs (v2, 2026-12-12 — replaces the v1 three-leg NULL-embed-only
gate, which could not see content drift):

  apparatus  katha.duckdb `apparatus` — NULL embedding_granite count AND a
             sha256 over (id, text) against the stamp
  doc        doc_index over doc/design/** + doc/procedures/** — sha256 of the
             live file set against the stamp (v1 was lexically always-fresh)
  story      render blockquotes vs store cells, verbatim (inline audit);
             content comparison is the check itself — no stamp
  ingest     the four gated census metrics vs doc/ingest_baseline.json;
             regression vs baseline = stale — no stamp
  git        HEAD stamp — stale when HEAD moved since the last apply
             (surfaces "new git content"; the git-log leg itself is live)
  parayana   pārāyaṇa audio mirror — per-verse m4a manifest/files and
             per-adhyaya combined m4a manifest/files vs shlokas.duckdb
  sana       verse store embeds (shlokas.duckdb) — NULL-embed count AND a
             sha256 over (parva, adhyaya, verse, sanskrit, english) compared
             against the stamp in fresh_stamps.json
  katha      story-render sections (katha.duckdb `sections`) — delegated to
             katha_fresh.py --check (per-section text_hash vs live re-parse)

The two long-running legs (sana, katha) come last in LEGS so a slow apply
never blocks the short legs.

`--apply` rebuilds: sana (sana_fresh --apply), katha (katha_fresh --update),
apparatus (apparatus_fresh --apply --embed), doc (in-process rebuild), git
(restamp), parayana (parayana_audio --apply + --combine for stale parvas).
story applies only when explicitly selected (`--legs story` — it rewrites
render blockquotes via helpers/render_resync.py); ingest is report-only in
both modes (converge via fix_sanskrit READING batches).

Usage:
  fresh.py --check [--legs sana,katha,...]
  fresh.py --check --apply          # make search-fresh APPLY=1

Each selected leg tees its check/apply output live to logs/fresh_<leg>.log
(rewritten per run, line-flushed so `tail -f logs/fresh_katha.log` works
while a long embed is running).
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io
from master_query import KATHA_DB, _freshness  # noqa: E402

ROOT = parva_io.ROOT
SHLOKAS_DB = parva_io.SHLOKAS_DB
DOC_DB = ROOT / "Parvas" / "database" / "doc_index.duckdb"
STAMPS = ROOT / "Parvas" / "database" / "fresh_stamps.json"
LOGS_DIR = ROOT / "logs"
DOC_GLOBS = ("doc/design/**/*.md", "doc/procedures/**/*.md")
STORIES_DIR = ROOT / "Parvas" / "Adi_Parva" / "stories"

# Check/apply order. The slow legs (sana: whole-store embed; katha: full
# story re-parse) run last so they never block the short legs.
LEGS = ("apparatus", "doc", "story", "ingest", "git", "parayana", "sana", "katha")


def _load_stamps() -> dict:
    try:
        return json.loads(STAMPS.read_text())
    except Exception:
        return {}


def _save_stamps(stamps: dict) -> None:
    STAMPS.write_text(json.dumps(stamps, indent=1))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# Per-leg live logs under logs/.  Each run rewrites logs/fresh_<leg>.log,
# flushing every line so `tail -f logs/fresh_<leg>.log` works while a long
# leg (katha/sana embed) is still running.
_LEG_LOGS: dict[str, object] = {}


def _init_leg_log(leg: str) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(LOGS_DIR / f"fresh_{leg}.log", "w", encoding="utf-8", buffering=1)
    fh.write(f"=== fresh {leg} {datetime.now().astimezone().isoformat(timespec='seconds')} ===\n")
    fh.flush()
    _LEG_LOGS[leg] = fh


def _leg_log(leg: str, msg: str) -> None:
    fh = _LEG_LOGS.get(leg)
    if fh is None:
        return
    if not msg.endswith("\n"):
        msg += "\n"
    fh.write(msg)
    fh.flush()


def _close_leg_logs() -> None:
    for fh in _LEG_LOGS.values():
        try:
            fh.close()
        except Exception:
            pass
    _LEG_LOGS.clear()


def _sha_rows(db: Path, table: str, cols: str, order: str = "") -> str:
    con = duckdb.connect(str(db), read_only=True)
    try:
        h = hashlib.sha256()
        for row in con.execute(f"SELECT {cols} FROM {table} {order}").fetchall():
            h.update("".join("" if c is None else str(c) for c in row).encode("utf-8"))
            h.update(b"")
    finally:
        con.close()
    return h.hexdigest()


def _null_embeds(db: Path, table: str, col: str) -> int:
    con = duckdb.connect(str(db), read_only=True)
    try:
        return con.execute(f"SELECT COUNT(*) FROM {table} WHERE {col} IS NULL").fetchone()[0]
    finally:
        con.close()


def _head() -> str:
    out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT)
    return out.stdout.strip()


# --------------------------------------------------------------------------- #
# leg checks — each returns (stale, detail, apply_hint)
# --------------------------------------------------------------------------- #

def leg_sana():
    emb = _null_embeds(SHLOKAS_DB, "shlokas", "embedding")
    if emb:
        return True, f"embedding_missing={emb}", "sana_fresh --apply"
    h = _sha_rows(SHLOKAS_DB, "shlokas", "parva, adhyaya, verse, sanskrit, english", "ORDER BY parva, adhyaya, verse")
    stamps = _load_stamps()
    st = stamps.get("sana")
    if not st or st.get("hash") != h:
        return True, "content hash differs from stamp" if st else "no stamp", "restamp (content changes need no rebuild when embeddings cover all rows)"
    return False, "fresh", ""


def leg_katha():
    r = subprocess.run([sys.executable, str(ROOT / "helpers" / "katha_fresh.py"), "--check"],
                       capture_output=True, text=True, cwd=ROOT)
    tail = (r.stdout + r.stderr).strip().splitlines()
    detail = tail[-1] if tail else f"rc={r.returncode}"
    return r.returncode != 0, detail, "katha_fresh --update"


def leg_apparatus():
    emb = _null_embeds(KATHA_DB, "apparatus", "embedding_granite")
    if emb:
        return True, f"embedding_granite_missing={emb}", "apparatus_fresh --apply --embed"
    h = _sha_rows(KATHA_DB, "apparatus", "id, text", "ORDER BY id")
    stamps = _load_stamps()
    st = stamps.get("apparatus")
    if not st or st.get("hash") != h:
        return True, "content hash differs from stamp" if st else "no stamp", "apparatus_fresh --apply"
    return False, "fresh", ""


def leg_doc():
    h = hashlib.sha256()
    n = 0
    for g in DOC_GLOBS:
        for p in sorted(ROOT.glob(g)):
            h.update(p.name.encode("utf-8"))
            h.update(p.read_bytes())
            n += 1
    stamps = _load_stamps()
    st = stamps.get("doc")
    if not st or st.get("hash") != h.hexdigest():
        return True, f"{n} doc files, hash {'differs from stamp' if st else 'unstamped'}", "rebuild doc_index"
    return False, f"{n} doc files fresh", ""


def leg_story():
    sys.path.insert(0, str(ROOT / "helpers"))
    import render_resync
    exact = drift = 0
    for parva in sorted(parva_io.PARVA_MAP):
        e, d, _files = render_resync.audit(parva)
        exact += e
        drift += d
    if drift:
        return True, f"blockquote drift={drift}", "render_resync --apply"
    return False, f"blockquotes verbatim ({exact})", ""


def leg_ingest():
    sys.path.insert(0, str(ROOT / "helpers"))
    import ingest_check
    base_path = ingest_check.DEFAULT_BASELINE
    if not base_path.exists():
        return True, "no baseline", "--update-baseline after convergence"
    base = json.loads(base_path.read_text())
    con = duckdb.connect(str(SHLOKAS_DB), read_only=True)
    try:
        worse = []
        summaries = []
        for parva in sorted(parva_io.PARVA_MAP):
            rows = ingest_check.fetch_rows(con, parva)
            out = ingest_check.store_counts(rows)
            entry = base.get(str(parva)) or {}
            if "english_prefix" in entry:
                fid, _sample = ingest_check.english_fidelity(
                    ingest_check.fetch_english_rows(con, parva),
                    ingest_check.md_english(parva),
                )
                out.update(fid)
            bad = ingest_check.regressed(entry, out)
            if bad:
                worse.append(f"parva{parva}: " + ", ".join(bad))
            summaries.append(f"p{parva} " + " ".join(f"{k}={out[k]}" for k in ingest_check.GATED if k in out))
    finally:
        con.close()
    if worse:
        return True, "regressed: " + "; ".join(worse), "fix via fix_sanskrit batches"
    return False, " ".join(summaries), ""


def leg_git():
    stamps = _load_stamps()
    st = stamps.get("git")
    head = _head()
    if not st or st.get("head") != head:
        return True, f"HEAD {head[:12]} {'unstamped' if not st else 'moved since ' + st.get('head', '?')[:12]}", "restamp"
    return False, f"HEAD {head[:12]}", ""


def _parayana_issues(parva: int):
    name, _short = parva_io.PARVA_MAP[parva]
    base = parva_io.PARVAS / name.replace(" ", "_") / "parayana"
    con = duckdb.connect(str(SHLOKAS_DB), read_only=True)
    try:
        verse_count = con.execute(
            "SELECT COUNT(*) FROM shlokas WHERE parva = ?", [parva]
        ).fetchone()[0]
        adhyaya_count = con.execute(
            "SELECT COUNT(DISTINCT adhyaya) FROM shlokas WHERE parva = ?", [parva]
        ).fetchone()[0]
    finally:
        con.close()
    issues = []
    try:
        am = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    except Exception:
        am = {}
    if not am:
        issues.append("verse manifest missing")
    else:
        verses = am.get("verses", [])
        if not am.get("complete") or len(verses) != verse_count or am.get("expected") != verse_count:
            issues.append(f"verse manifest {len(verses)}/{verse_count} (complete={am.get('complete')})")
        missing = bad = 0
        for e in verses:
            p = base / str(e.get("path", ""))
            try:
                st = p.stat()
                if st.st_size != int(e.get("bytes", -1)):
                    bad += 1
            except OSError:
                missing += 1
        if missing or bad:
            issues.append(f"verse files missing={missing} bad_size={bad}")

    try:
        cm = json.loads((base / "adhyaya_manifest.json").read_text(encoding="utf-8"))
    except Exception:
        cm = {}
    if not cm:
        issues.append("adhyaya manifest missing")
    else:
        ads = cm.get("adhyayas", [])
        if not cm.get("complete") or len(ads) != adhyaya_count or cm.get("expected_adhyayas") != adhyaya_count:
            issues.append(f"adhyaya manifest {len(ads)}/{adhyaya_count} (complete={cm.get('complete')})")
        missing = bad = 0
        for e in ads:
            p = base / str(e.get("path", ""))
            try:
                st = p.stat()
                if st.st_size != int(e.get("bytes", -1)):
                    bad += 1
            except OSError:
                missing += 1
        if missing or bad:
            issues.append(f"adhyaya files missing={missing} bad_size={bad}")
    return issues, verse_count, adhyaya_count


def leg_parayana():
    problems = []
    bits = []
    for parva in sorted(parva_io.PARVA_MAP):
        issues, vc, ac = _parayana_issues(parva)
        if issues:
            problems.append(f"p{parva}: " + ", ".join(issues))
        else:
            bits.append(f"p{parva}={vc}v/{ac}a")
    if problems:
        return True, "; ".join(problems), "parayana_audio --apply/--combine (workers 2/3)"
    return False, "audio+combined " + " ".join(bits), ""


CHECKS = {
    "sana": leg_sana,
    "katha": leg_katha,
    "apparatus": leg_apparatus,
    "doc": leg_doc,
    "story": leg_story,
    "ingest": leg_ingest,
    "git": leg_git,
    "parayana": leg_parayana,
}


# --------------------------------------------------------------------------- #
# apply paths
# --------------------------------------------------------------------------- #

def _run(cmd: list, label: str) -> bool:
    line = f"  [{label}] $ {' '.join(cmd)}"
    print(line)
    _leg_log(label, line)
    fh = _LEG_LOGS.get(label)
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"  # keep child progress lines live in the log
    proc = subprocess.Popen(
        cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, env=env,
    )
    assert proc.stdout is not None
    for out in proc.stdout:
        sys.stdout.write(out)
        sys.stdout.flush()
        if fh is not None:
            fh.write(out)
            fh.flush()
    rc = proc.wait()
    _leg_log(label, f"  [{label}] exit={rc}")
    return rc == 0


def apply_legs(stale_legs: list, selected: set, apply_story: bool) -> None:
    stamps = _load_stamps()
    for leg in stale_legs:
        if leg not in selected:
            continue
        msg = f"apply {leg}:"
        print(msg)
        _leg_log(leg, f"[{_now()}] {msg}")
        if leg == "sana":
            if _run([sys.executable, str(ROOT / "helpers" / "sana_fresh.py"), "--apply", "--parva", "0"], "sana"):
                emb = _null_embeds(SHLOKAS_DB, "shlokas", "embedding")
                if emb == 0:
                    stamps["sana"] = {"hash": _sha_rows(SHLOKAS_DB, "shlokas", "parva, adhyaya, verse, sanskrit, english", "ORDER BY parva, adhyaya, verse"), "at": _now()}
                    _save_stamps(stamps)
                    _leg_log("sana", "[sana] stamped")
        elif leg == "katha":
            _run([sys.executable, str(ROOT / "helpers" / "katha_fresh.py"), "--update"], "katha")
        elif leg == "apparatus":
            if _null_embeds(KATHA_DB, "apparatus", "embedding_granite") == 0:
                # table fully embedded — the only drift is the stamp
                stamps["apparatus"] = {"hash": _sha_rows(KATHA_DB, "apparatus", "id, text", "ORDER BY id"), "at": _now()}
                _save_stamps(stamps)
                msg = "  [apparatus] table healthy — stamped"
                print(msg)
                _leg_log("apparatus", msg)
            else:
                if _run([sys.executable, str(ROOT / "helpers" / "apparatus_fresh.py"), "--apply", "--embed"], "apparatus"):
                    stamps["apparatus"] = {"hash": _sha_rows(KATHA_DB, "apparatus", "id, text", "ORDER BY id"), "at": _now()}
                    _save_stamps(stamps)
                    _leg_log("apparatus", "[apparatus] stamped")
        elif leg == "doc":
            build_doc_index()
            h = hashlib.sha256()
            for g in DOC_GLOBS:
                for p in sorted(ROOT.glob(g)):
                    h.update(p.name.encode("utf-8"))
                    h.update(p.read_bytes())
            stamps["doc"] = {"hash": h.hexdigest(), "at": _now()}
            _save_stamps(stamps)
            _leg_log("doc", "[doc] stamped")
        elif leg == "story":
            if apply_story:
                _run([sys.executable, str(ROOT / "helpers" / "render_resync.py"), "--apply"], "story")
            else:
                msg = "  [story] skipped — rewrite renders only via --legs story (invasive)"
                print(msg)
                _leg_log("story", msg)
        elif leg == "git":
            stamps["git"] = {"head": _head(), "at": _now()}
            _save_stamps(stamps)
            msg = "  [git] HEAD stamped"
            print(msg)
            _leg_log("git", msg)
        elif leg == "parayana":
            for parva in sorted(parva_io.PARVA_MAP):
                issues, _vc, _ac = _parayana_issues(parva)
                if not issues:
                    continue
                _run([sys.executable, str(ROOT / "helpers" / "parayana_audio.py"),
                      "--apply", "--parva", str(parva), "--workers", "2"], "parayana")
                _run([sys.executable, str(ROOT / "helpers" / "parayana_audio.py"),
                      "--combine", "--parva", str(parva), "--workers", "3"], "parayana")
        elif leg == "ingest":
            msg = "  [ingest] report-only — converge via fix_sanskrit READING batches, then --update-baseline"
            print(msg)
            _leg_log("ingest", msg)


def build_doc_index():
    """Rebuild the doc leg (lexical v1): doc_index(path, line_no, line_text)."""
    import doc_query
    lines = doc_query._doc_lines()
    con = duckdb.connect(str(DOC_DB))
    try:
        con.execute("DROP TABLE IF EXISTS doc_index")
        con.execute("CREATE TABLE doc_index (path VARCHAR, line_no INTEGER, line_text VARCHAR)")
        con.executemany("INSERT INTO doc_index (path, line_no, line_text) VALUES (?, ?, ?)", lines)
        con.execute("CREATE INDEX IF NOT EXISTS idx_doc_path ON doc_index(path)")
    finally:
        con.close()
    msg = f"  doc index rebuilt: {len(lines)} lines"
    print(msg)
    _leg_log("doc", msg)


def main():
    t0 = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--legs", default=None,
                    help="comma-separated leg subset (default: all eight; "
                         "story apply is invasive — only runs when --legs names it)")
    a = ap.parse_args()

    default_all = a.legs is None
    selected = {x.strip() for x in (a.legs or ",".join(LEGS)).split(",") if x.strip()}
    unknown = selected - set(LEGS)
    if unknown:
        raise SystemExit(f"unknown legs: {sorted(unknown)}; have: {', '.join(LEGS)}")

    for leg in LEGS:
        if leg in selected:
            _init_leg_log(leg)

    try:
        print("freshness report (v2):")
        stale = []
        for leg in LEGS:
            if leg not in selected:
                continue
            try:
                bad, detail, hint = CHECKS[leg]()
            except Exception as e:
                bad, detail, hint = True, f"ERROR {type(e).__name__}: {e}", "investigate"
            line = f"  {leg:10s} {'STALE' if bad else 'fresh':6s} {detail}" + (
                f"  [apply: {hint}]" if bad and hint else ""
            )
            print(line)
            _leg_log(leg, f"[{_now()}] check: {line.strip()}")
            if bad:
                stale.append(leg)

        if a.apply and stale:
            apply_legs(stale, selected, apply_story=not default_all)
            print("post-apply recheck:")
            rc = 0
            for leg in LEGS:
                if leg not in selected:
                    continue
                try:
                    bad, detail, hint = CHECKS[leg]()
                except Exception as e:
                    bad, detail, hint = True, f"ERROR {type(e).__name__}: {e}", "investigate"
                line = f"  {leg:10s} {'STALE' if bad else 'fresh':6s} {detail}"
                print(line)
                _leg_log(leg, f"[{_now()}] recheck: {line.strip()}")
                if bad:
                    rc = 1
        else:
            rc = 1 if stale else 0

        summary = f"elapsed {time.time() - t0:.1f}s — {'ALL FRESH' if not stale else 'stale legs: ' + ', '.join(stale)}"
        print(summary)
        for leg in LEGS:
            if leg in selected:
                _leg_log(leg, f"[{_now()}] {summary}")
        return rc
    finally:
        _close_leg_logs()


if __name__ == "__main__":
    sys.exit(main())
