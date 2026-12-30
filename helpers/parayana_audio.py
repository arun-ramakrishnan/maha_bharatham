#!/usr/bin/env python3
"""Mirror per-verse Vāgdhenu pārāyaṇa m4a audio for one Mahābhārata parva.

Audio comes from itihasa.io's public R2 bucket (the same Kumbhakonam edition
and verse numbering as our store).  Files are stored in the parva's
gitignored `parayana/` subdir:

    Parvas/<Name>_Parva/parayana/audio/<adhyaya>/<verse>.m4a
    Parvas/<Name>_Parva/parayana/manifest.json

Usage:
    parayana_audio.py --check --parva 1 [--adhyaya 1]
    parayana_audio.py --apply --parva 1 [--adhyaya 1] [--workers 8] [--force]
    parayana_audio.py --combine --parva 1 [--adhyaya 1] [--workers 4] [--force]

`--combine` concatenates the per-verse m4a files of each adhyaya into
`parayana/adhyaya/<adhyaya>.m4a` with ffmpeg's concat demuxer and `-c copy`
(lossless AAC pass-through; no re-encode), writing `adhyaya_manifest.json`.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/home/arun/Research/sanathanam")
sys.path.insert(0, str(ROOT / "helpers"))
import duckdb  # noqa: E402
import parva_io  # noqa: E402

SOURCE_MANIFEST_URL = "https://itihasa.io/api/audio-manifest?work=mahabharata"
AUDIO_BASE = "https://pub-923e62a110d84cf1a4d833aad477ee59.r2.dev/mb"
SOURCE_ENGINE = "Vāgdhenu (Prof. Prathosh A.P., IISc Bengaluru) via itihasa.io R2"
USER_AGENT = "sanathanam-parayana-audio/1.0"
LOGS_DIR = ROOT / "logs"


class Logger:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(path, "w", encoding="utf-8", buffering=1)
        self._lock = threading.Lock()

    def __call__(self, msg: str, end: str = "\n") -> None:
        line = f"{msg}{end}"
        with self._lock:
            sys.stdout.write(line)
            sys.stdout.flush()
            self._fh.write(line)
            self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fetch_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _parva_paths(parva: int) -> tuple[Path, Path, Path]:
    name, _short = parva_io.PARVA_MAP[parva]
    pdir = parva_io.PARVAS / name.replace(" ", "_")
    base = pdir / "parayana"
    return base, base / "audio", base / "manifest.json"


def _combine_paths(parva: int) -> tuple[Path, Path, Path]:
    base, _audio_dir, _manifest = _parva_paths(parva)
    return base, base / "adhyaya", base / "adhyaya_manifest.json"


def _rows(parva: int, adhyaya: int | None = None) -> list[tuple[int, int, int]]:
    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    try:
        sql = "SELECT parva, adhyaya, verse FROM shlokas WHERE parva = ?"
        params: list = [parva]
        if adhyaya is not None:
            sql += " AND adhyaya = ?"
            params.append(adhyaya)
        sql += " ORDER BY adhyaya, verse"
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def _audio_path(audio_dir: Path, adhyaya: int, verse: int) -> Path:
    return audio_dir / str(adhyaya) / f"{verse}.m4a"


def _valid_m4a(path: Path) -> bool:
    try:
        if path.stat().st_size < 100:
            return False
        with open(path, "rb") as fh:
            head = fh.read(12)
        return len(head) >= 8 and head[4:8] == b"ftyp"
    except OSError:
        return False


def _source_url(parva: int, adhyaya: int, verse: int, updated_at: int) -> str:
    return f"{AUDIO_BASE}/{parva}/{adhyaya}/{verse}.m4a?v={updated_at}"


def _download_one(row, parva, updated_at, audio_dir, force, log):
    p, adhyaya, verse = row
    path = _audio_path(audio_dir, adhyaya, verse)
    rel = path.relative_to(audio_dir.parent).as_posix()
    if not force and _valid_m4a(path):
        return {
            "ok": True, "reused": True, "row": row,
            "entry": {
                "parva": p, "adhyaya": adhyaya, "verse": verse,
                "path": rel, "bytes": path.stat().st_size,
                "sha256": _sha256(path), "source_url": _source_url(p, adhyaya, verse, updated_at),
            },
        }
    url = _source_url(p, adhyaya, verse, updated_at)
    last_err = None
    for attempt in range(1, 5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            if len(data) < 100 or data[4:8] != b"ftyp":
                raise ValueError(f"unexpected payload ({len(data)} bytes, not m4a)")
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".m4a.part")
            tmp.write_bytes(data)
            tmp.replace(path)
            return {
                "ok": True, "reused": False, "row": row,
                "entry": {
                    "parva": p, "adhyaya": adhyaya, "verse": verse,
                    "path": rel, "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "source_url": url,
                },
            }
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
            if e.code in (400, 401, 403, 404, 410):
                break
        except Exception as e:  # network/timeout/payload
            last_err = f"{type(e).__name__}: {e}"
        if attempt < 4:
            time.sleep(0.5 * attempt)
    log(f"  FAIL {p}.{adhyaya}.{verse}: {last_err}")
    return {"ok": False, "row": row, "error": last_err}


def _probe_duration(path: Path) -> float | None:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=30,
        )
        return round(float(r.stdout.strip()), 3) if r.returncode == 0 and r.stdout.strip() else None
    except Exception:
        return None


def _concat_adhyaya(parva: int, adhyaya: int, audio_dir: Path, out_dir: Path,
                    force: bool, log: Logger) -> dict:
    rows = _rows(parva, adhyaya)
    if not rows:
        return {"ok": True, "skipped": True, "adhyaya": adhyaya, "reason": "no rows"}
    missing = []
    files = []
    for _p, a, v in rows:
        path = _audio_path(audio_dir, a, v)
        if not _valid_m4a(path):
            missing.append(f"{parva}.{a}.{v}")
        else:
            files.append(path.resolve())
    if missing:
        log(f"  combine skip {parva}.{adhyaya}: missing {len(missing)} files")
        return {"ok": False, "adhyaya": adhyaya, "missing": missing}
    out = out_dir / f"{adhyaya}.m4a"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not force and _valid_m4a(out):
        dur = _probe_duration(out)
        return {
            "ok": True, "reused": True, "adhyaya": adhyaya,
            "entry": {
                "adhyaya": adhyaya,
                "verse_start": rows[0][2],
                "verse_end": rows[-1][2],
                "verse_count": len(rows),
                "path": f"adhyaya/{adhyaya}.m4a",
                "bytes": out.stat().st_size,
                "duration": dur,
                "sha256": _sha256(out),
            },
        }
    fd, list_name = tempfile.mkstemp(prefix=f"concat_{parva}_{adhyaya}_", suffix=".txt",
                                     dir=str(out_dir))
    os.close(fd)
    list_path = Path(list_name)
    tmp_out = out.with_name(f"{adhyaya}.tmp.m4a")
    try:
        with open(list_path, "w", encoding="utf-8") as fh:
            for p in files:
                s = str(p).replace("'", "'\\''")
                fh.write(f"file '{s}'\n")
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(list_path),
            "-c", "copy", "-movflags", "+faststart", str(tmp_out),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if r.returncode != 0 or not _valid_m4a(tmp_out):
            raise RuntimeError(f"ffmpeg rc={r.returncode}: {r.stderr[:400]}")
        tmp_out.replace(out)
    finally:
        try:
            list_path.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            if tmp_out.exists():
                tmp_out.unlink()
        except Exception:
            pass
    dur = _probe_duration(out)
    log(f"  combined {parva}.{adhyaya}: {len(rows)} verses {out.stat().st_size} B "
        f"{dur}s -> {out.relative_to(out.parent.parent)}")
    return {
        "ok": True, "reused": False, "adhyaya": adhyaya,
        "entry": {
            "adhyaya": adhyaya,
            "verse_start": rows[0][2],
            "verse_end": rows[-1][2],
            "verse_count": len(rows),
            "path": f"adhyaya/{adhyaya}.m4a",
            "bytes": out.stat().st_size,
            "duration": dur,
            "sha256": _sha256(out),
        },
    }


def _write_combine_manifest(path: Path, parva: int, entries: dict[int, dict],
                            failed: list[int], log: Logger) -> None:
    adhyayas = _rows(parva)
    expected = sorted({a for _p, a, _v in adhyayas})
    ordered = [entries[a] for a in expected if a in entries]
    missing = [a for a in expected if a not in entries]
    data = {
        "work": "mahabharata",
        "parva": parva,
        "parva_name": parva_io.PARVA_MAP[parva][0],
        "source_engine": "Vāgdhenu (Prof. Prathosh A.P., IISc Bengaluru) via itihasa.io R2",
        "format": "m4a",
        "concat": "ffmpeg concat demuxer -c copy (lossless AAC pass-through)",
        "generated_at": _utc_now(),
        "expected_adhyayas": len(expected),
        "complete": not missing,
        "missing_adhyayas": missing,
        "adhyayas": ordered,
    }
    _write_manifest(path, data)
    log(f"combine manifest: {path} adhyayas={len(ordered)}/{len(expected)} "
        f"missing={len(missing)}")


def cmd_combine(parva: int, adhyaya: int | None, audio_dir: Path, out_dir: Path,
                manifest_path: Path, workers: int, force: bool, log: Logger) -> int:
    adhyayas = sorted({a for _p, a, _v in _rows(parva, adhyaya)})
    log(f"parayana combine: parva={parva} adhyaya={adhyaya or 'all'} "
        f"adhyayas={len(adhyayas)} workers={workers} force={force}")
    existing = _load_manifest(manifest_path)
    entries = {int(e["adhyaya"]): e for e in existing.get("adhyayas", []) if "adhyaya" in e}
    failed = []
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = {ex.submit(_concat_adhyaya, parva, a, audio_dir, out_dir, force, log): a
                for a in adhyayas}
        done = 0
        for fut in cf.as_completed(futs):
            a = futs[fut]
            res = fut.result()
            done += 1
            if res["ok"] and "entry" in res:
                entries[a] = res["entry"]
            else:
                failed.append(a)
            if done % 20 == 0 or done == len(adhyayas):
                log(f"[{time.strftime('%H:%M:%S')}] combined {done}/{len(adhyayas)} "
                    f"failed={len(failed)}")
                if adhyaya is None:
                    _write_combine_manifest(manifest_path, parva, entries, failed, log)
    if adhyaya is None:
        _write_combine_manifest(manifest_path, parva, entries, failed, log)
    log(f"combine done: adhyayas={len(adhyayas)} failed={len(failed)} "
        f"elapsed={time.time() - t0:.1f}s")
    return 0 if not failed else 1


def _load_manifest(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_manifest(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def _manifest_entries(manifest: dict) -> dict[tuple[int, int, int], dict]:
    out = {}
    for e in manifest.get("verses", []) or []:
        try:
            out[(int(e["parva"]), int(e["adhyaya"]), int(e["verse"]))] = e
        except Exception:
            continue
    return out


def cmd_check(parva: int, adhyaya: int | None, audio_dir: Path, manifest_path: Path, log: Logger) -> int:
    rows = _rows(parva, adhyaya)
    manifest = _load_manifest(manifest_path)
    entries = _manifest_entries(manifest)
    missing = []
    for p, a, v in rows:
        path = _audio_path(audio_dir, a, v)
        if not _valid_m4a(path):
            missing.append((p, a, v))
    expected_keys = set(rows)
    extra_keys = set(entries) - expected_keys if adhyaya is None else set()
    manifest_missing = [k for k in rows if k not in entries]
    log(f"parayana check: parva={parva} adhyaya={adhyaya or 'all'} expected={len(rows)} "
        f"present={len(rows) - len(missing)} missing={len(missing)} "
        f"manifest_entries={len(entries)} manifest_missing={len(manifest_missing)} "
        f"extra_manifest={len(extra_keys)}")
    if missing:
        log(f"  first missing: {missing[:10]}")
    if missing or extra_keys or (adhyaya is None and manifest_missing):
        return 1
    return 0


def cmd_apply(parva: int, adhyaya: int | None, audio_dir: Path, manifest_path: Path,
              workers: int, force: bool, log: Logger) -> int:
    rows = _rows(parva, adhyaya)
    log(f"parayana apply: parva={parva} adhyaya={adhyaya or 'all'} rows={len(rows)} "
        f"workers={workers} force={force}")
    manifest = _load_manifest(manifest_path)
    updated_at = int(manifest.get("source_updated_at") or 0)
    if not updated_at:
        try:
            src = _fetch_json(SOURCE_MANIFEST_URL)
            updated_at = int(src.get("updated_at") or 2)
            log(f"source manifest: format={src.get('format')} "
                f"total_audio_files={src.get('total_audio_files')} "
                f"updated_at={updated_at} available_sargas={len(src.get('available_sargas', []))}")
        except Exception as e:
            log(f"source manifest fetch failed ({e}); using fallback ?v=2")
            updated_at = 2

    entries = _manifest_entries(manifest)
    ok = reused = failed = 0
    failures = []
    completed = 0
    total = len(rows)
    t0 = time.time()
    lock = threading.Lock()

    def progress_line(done: int, total_n: int, ok_n: int, failed_n: int, reused_n: int) -> str:
        el = max(time.time() - t0, 1e-6)
        rate = done / el
        eta = (total_n - done) / rate if rate else 0
        return (f"[{time.strftime('%H:%M:%S')}] {done}/{total_n} "
                f"ok={ok_n} reused={reused_n} failed={failed_n} "
                f"{rate:.1f}/s eta={eta:.0f}s")

    def save_manifest() -> None:
        ordered = [entries[k] for k in sorted(entries) if k[0] == parva]
        missing_after = []
        if adhyaya is None:
            missing_after = [f"{p}.{a}.{v}" for p, a, v in rows
                             if not _valid_m4a(_audio_path(audio_dir, a, v))]
        data = {
            "work": "mahabharata",
            "parva": parva,
            "parva_name": parva_io.PARVA_MAP[parva][0],
            "source_engine": SOURCE_ENGINE,
            "source_manifest": SOURCE_MANIFEST_URL,
            "source_updated_at": updated_at,
            "url_template": AUDIO_BASE + "/" + str(parva) + "/{adhyaya}/{verse}.m4a?v={updated_at}",
            "format": "m4a",
            "codec": "aac",
            "sample_rate": 24000,
            "channels": 1,
            "fetched_at": _utc_now(),
            "expected": total if adhyaya is None else manifest.get("expected", total),
            "complete": not missing_after if adhyaya is None else manifest.get("complete", False),
            "missing": missing_after if adhyaya is None else manifest.get("missing", []),
            "verses": ordered,
        }
        _write_manifest(manifest_path, data)

    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(_download_one, r, parva, updated_at, audio_dir, force, log) for r in rows]
        for fut in cf.as_completed(futs):
            res = fut.result()
            completed += 1
            if res["ok"]:
                ok += 1
                if res.get("reused"):
                    reused += 1
                with lock:
                    entries[res["row"]] = res["entry"]
            else:
                failed += 1
                failures.append(res)
            if completed % 100 == 0 or completed == total:
                log(progress_line(completed, total, ok, failed, reused))
                try:
                    save_manifest()
                except Exception as e:
                    log(f"  manifest write warning: {e}")

    save_manifest()
    log(f"done: ok={ok} reused={reused} failed={failed} elapsed={time.time() - t0:.1f}s "
        f"manifest={manifest_path}")
    if failed:
        sample = [f"{r['row'][0]}.{r['row'][1]}.{r['row'][2]}" for r in failures[:20]]
        log(f"failures: {sample}")
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--parva", type=int, required=True, help="parva number (1-5; PARVA_MAP)")
    ap.add_argument("--adhyaya", type=int, default=None, help="restrict to one adhyaya")
    ap.add_argument("--check", action="store_true", help="verify local coverage only")
    ap.add_argument("--apply", action="store_true", help="download missing m4a files")
    ap.add_argument("--combine", action="store_true",
                    help="concatenate per-adhyaya m4a (ffmpeg concat -c copy)")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--force", action="store_true", help="re-download/re-combine existing files")
    ap.add_argument("--log", type=Path, default=None)
    args = ap.parse_args()
    if args.parva not in parva_io.PARVA_MAP:
        raise SystemExit(f"parva {args.parva} not in PARVA_MAP: {sorted(parva_io.PARVA_MAP)}")
    if not (args.check or args.apply or args.combine):
        ap.print_help()
        return 2

    base, audio_dir, manifest_path = _parva_paths(args.parva)
    log_path = args.log or (LOGS_DIR / (
        f"parayana_combine_parva{args.parva}.log" if args.combine and not args.apply
        else f"parayana_audio_parva{args.parva}.log"))
    log = Logger(log_path)
    try:
        log(f"=== parayana_audio {_utc_now()} parva={args.parva} adhyaya={args.adhyaya or 'all'} ===")
        rc = 0
        if args.apply:
            rc = cmd_apply(args.parva, args.adhyaya, audio_dir, manifest_path,
                           args.workers, args.force, log)
        if args.combine:
            _base, combine_dir, combine_manifest = _combine_paths(args.parva)
            rc2 = cmd_combine(args.parva, args.adhyaya, audio_dir, combine_dir,
                              combine_manifest, args.workers, args.force, log)
            rc = rc or rc2
        if args.check or args.apply:
            rc2 = cmd_check(args.parva, args.adhyaya, audio_dir, manifest_path, log)
            rc = rc or rc2
        log(f"elapsed summary: exit={rc} log={log_path}")
        return rc
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
