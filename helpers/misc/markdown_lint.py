#!/usr/bin/env python3
"""Markdown lint wrapper for sanathanam (validation layer S3).

Pinned markdownlint-cli2, LINT-ONLY (no --fix), Node-SKIP convention
(exit 0 when node/npx is absent). Corpus globs live in the wrapper argv;
the config doc/okf/.markdownlint-cli2.jsonc carries only rules/overrides.
A sqlite sidecar cache keyed by content hash + config hash + cli2 version
lints only changed/new files; --full bypasses the cache and streams raw
cli2 output.

Usage:
  markdown_lint.py          # cached digest (gate)
  markdown_lint.py --full   # raw cli2 output, uncached
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MARKDOWNLINT_CLI2_VERSION = "0.23.2"
CONFIG_PATH = ROOT / "doc" / "okf" / ".markdownlint-cli2.jsonc"
CONFIG_REL = CONFIG_PATH.relative_to(ROOT).as_posix()
CACHE_DB = ROOT / "Parvas" / "database" / "md_lint_cache.sqlite"
CORPUS_GLOBS = ["doc/**/*.md", "Parvas/*/stories/**/*.md"]
_SAMPLE_LINES = 15
_VIOLATION = re.compile(
    r"^.+?:\d+(?::\d+)?\s+(?:error|warning)\s+(MD\d+)(?:/\S+)?\s"
)


def _jsonc_loads(text: str) -> dict:
    """Parse JSONC (// and /* */ comments) honoring string literals."""
    out: list[str] = []
    i, n, in_str = 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif c == "/" and text[i + 1 : i + 2] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif c == "/" and text[i + 1 : i + 2] == "*":
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            out.append(" ")
        else:
            out.append(c)
        i += 1
    return json.loads("".join(out))


def _corpus_files() -> list[Path]:
    try:
        cfg = _jsonc_loads(CONFIG_PATH.read_text(encoding="utf-8"))
        ignores = [str(p) for p in cfg.get("ignores", [])]
    except (OSError, ValueError) as exc:
        print(f"WARNING: {CONFIG_PATH.name} unreadable/unparseable ({exc}); cache disabled")
        return []
    files: set[Path] = set()
    for pat in CORPUS_GLOBS:
        files.update(p for p in ROOT.glob(pat) if p.is_file())
    out = []
    for f in sorted(files):
        rel = f.relative_to(ROOT).as_posix()
        if not any(fnmatch.fnmatch(rel, ign) for ign in ignores):
            out.append(f)
    return out


def _cache_key(f: Path) -> str:
    return f.relative_to(ROOT).as_posix()


def _hash_file(f: Path) -> str:
    return hashlib.blake2b(f.read_bytes(), digest_size=16).hexdigest()


def _config_signature() -> str:
    try:
        raw = CONFIG_PATH.read_bytes()
    except OSError:
        raw = b""
    return hashlib.blake2b(
        raw + MARKDOWNLINT_CLI2_VERSION.encode(), digest_size=16
    ).hexdigest()


def _cache_open() -> sqlite3.Connection | None:
    try:
        CACHE_DB.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(CACHE_DB)
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS verdicts ("
            "path TEXT PRIMARY KEY, hash TEXT NOT NULL, violations TEXT NOT NULL)"
        )
        return conn
    except sqlite3.Error:
        return None


def _base_cmd() -> list[str]:
    return [
        shutil.which("npx") or "npx",
        "-y",
        f"markdownlint-cli2@{MARKDOWNLINT_CLI2_VERSION}",
        "--config",
        CONFIG_REL,
    ]


def _digest_lines(lines: list[str]) -> tuple[int, int, Counter[str]]:
    rules: Counter[str] = Counter()
    files: set[str] = set()
    for line in lines:
        m = _VIOLATION.match(line)
        if m:
            rules[m.group(1)] += 1
            files.add(line.split(":", 1)[0])
    return sum(rules.values()), len(files), rules


def _split_stale(conn: sqlite3.Connection, files: list[Path]):
    sig = _config_signature()
    meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
    if meta.get("config_hash") != sig:
        conn.execute("DELETE FROM verdicts")
        conn.execute(
            "INSERT OR REPLACE INTO meta VALUES ('config_hash', ?)", (sig,)
        )
        conn.commit()
    rows = {
        p: (h, v)
        for p, h, v in conn.execute(
            "SELECT path, hash, violations FROM verdicts"
        ).fetchall()
    }
    cached: dict[str, list[str]] = {}
    stale: list[tuple[str, str]] = []
    for f in files:
        key = _cache_key(f)
        recorded = rows.get(key)
        digest = _hash_file(f)
        if recorded and recorded[0] == digest:
            cached[key] = json.loads(recorded[1])
        else:
            stale.append((key, digest))
    live = {_cache_key(f) for f in files}
    dead = [(p,) for p in rows if p not in live]
    if dead:
        conn.executemany("DELETE FROM verdicts WHERE path = ?", dead)
        conn.commit()
    return cached, stale


def _run_cli(files: list[str]) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            _base_cmd() + files,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"markdown_lint: cli2 execution failed: {exc}", file=sys.stderr)
        return None


def _uncached_run(stream: bool) -> int:
    cmd = _base_cmd() + CORPUS_GLOBS
    try:
        if stream:
            return subprocess.run(cmd, cwd=ROOT, timeout=600).returncode
        res = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"markdown_lint: cli2 execution failed: {exc}", file=sys.stderr)
        return 2
    if res.returncode not in (0, 1):
        if res.stderr:
            print(res.stderr.rstrip(), file=sys.stderr)
        return res.returncode
    lines = [ln for ln in res.stdout.splitlines() if _VIOLATION.match(ln)]
    return _report(lines, None)


def _report(lines: list[str], total_files: int | None) -> int:
    nviol, nfiles, rules = _digest_lines(lines)
    if nviol:
        print(f"✗ {nviol} markdown violation(s) in {nfiles} file(s)")
        if rules:
            print("  rules: " + ", ".join(f"{k}={v}" for k, v in rules.most_common()))
        for ln in lines[-_SAMPLE_LINES:]:
            print(f"      {ln}")
        return 1
    suffix = f" ({total_files} file(s))" if total_files is not None else ""
    print(f"✓ markdown lint clean{suffix}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--full", action="store_true", help="raw cli2 output, uncached")
    args = ap.parse_args(argv)
    if not shutil.which("npx") or not shutil.which("node"):
        print("SKIP: node/npx not found on PATH (markdown lint skipped)")
        return 0
    if args.full:
        return _uncached_run(stream=True)
    files = _corpus_files()
    if not files or not CONFIG_PATH.exists():
        print("markdown_lint: corpus walk failed; running uncached full pass")
        return _uncached_run(stream=False)
    conn = _cache_open()
    if conn is None:
        print("WARNING: md lint cache unavailable; running uncached pass")
        return _uncached_run(stream=False)
    try:
        cached, stale = _split_stale(conn, files)
        if stale:
            res = _run_cli([key for key, _ in stale])
            if res is None:
                return 2
            if res.returncode not in (0, 1):
                if res.stderr:
                    print(res.stderr.rstrip(), file=sys.stderr)
                return res.returncode
            by_path: dict[str, list[str]] = {key: [] for key, _ in stale}
            for line in res.stdout.splitlines():
                if _VIOLATION.match(line):
                    by_path.setdefault(line.split(":", 1)[0], []).append(line)
            rows = [
                (key, digest, json.dumps(by_path.get(key, []), ensure_ascii=False))
                for key, digest in stale
            ]
            conn.executemany(
                "INSERT OR REPLACE INTO verdicts VALUES (?, ?, ?)", rows
            )
            conn.commit()
            for key, _ in stale:
                cached[key] = by_path.get(key, [])
        conn.close()
    except sqlite3.Error as exc:
        print(f"WARNING: md lint cache error ({exc}); running uncached pass")
        return _uncached_run(stream=False)
    lines = [ln for key in sorted(cached) for ln in cached[key]]
    print(
        f"markdown_lint: {len(files)} file(s), "
        f"{len(stale)} linted, {len(files) - len(stale)} cached"
    )
    return _report(lines, len(files))


if __name__ == "__main__":
    sys.exit(main())
