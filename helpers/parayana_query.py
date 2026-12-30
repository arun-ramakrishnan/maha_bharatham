#!/usr/bin/env python3
"""Resolve local pārāyaṇa audio for one parva, adhyaya, or verse.

Examples:
  parayana_query.py --parva 5 --adhyaya 33 --verse 1
  parayana_query.py --parva 5 --adhyaya 33
  parayana_query.py --parva 5 --summary
  parayana_query.py --parva 5 --adhyaya 33 --verse 1 --json
  parayana_query.py --parva 5 --adhyaya 33 --verse 1 --play

Reads the gitignored manifests written by helpers/parayana_audio.py.  Exit
codes: 0 ok, 1 not found/missing file, 2 usage.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path("/home/arun/Research/sanathanam")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402
import parayana_audio as PA  # noqa: E402


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _fmt_dur(sec) -> str:
    if sec is None:
        return "?"
    sec = float(sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _exists(p: Path) -> bool:
    return p.is_file() and p.stat().st_size > 0


def resolve(parva: int, adhyaya: int | None, verse: int | None) -> dict:
    name = parva_io.PARVA_MAP[parva][0]
    base, audio_dir, manifest_path = PA._parva_paths(parva)
    cbase, cdir, cmanifest_path = PA._combine_paths(parva)
    am = _load(manifest_path)
    cm = _load(cmanifest_path)
    adh_entries = {int(e["adhyaya"]): e for e in cm.get("adhyayas", [])
                   if "adhyaya" in e}
    verse_entries = {(int(e["adhyaya"]), int(e["verse"])): e
                     for e in am.get("verses", [])
                     if "adhyaya" in e and "verse" in e}

    if parva not in parva_io.PARVA_MAP:
        raise KeyError(parva)

    if adhyaya is None:
        ads = cm.get("adhyayas", [])
        return {
            "kind": "parva_summary",
            "parva": parva,
            "parva_name": name,
            "verse_manifest": str(manifest_path),
            "verse_manifest_complete": bool(am.get("complete")),
            "verses": len(am.get("verses", [])),
            "expected_verses": am.get("expected"),
            "adhyaya_manifest": str(cmanifest_path),
            "adhyaya_manifest_complete": bool(cm.get("complete")),
            "adhyayas": len(ads),
            "expected_adhyayas": cm.get("expected_adhyayas"),
            "audio_dir": str(audio_dir),
            "combined_dir": str(cdir),
            "total_duration": round(sum(float(e.get("duration") or 0) for e in ads), 3),
            "total_bytes": sum(int(e.get("bytes") or 0) for e in ads),
            "missing_adhyayas": cm.get("missing_adhyayas", []),
        }

    if verse is not None:
        e = verse_entries.get((adhyaya, verse))
        if e is None:
            return {"kind": "verse", "parva": parva, "adhyaya": adhyaya,
                    "verse": verse, "found": False, "error": "not in manifest"}
        vpath = base / e["path"]
        ce = adh_entries.get(adhyaya)
        cpath = cbase / ce["path"] if ce else None
        return {
            "kind": "verse",
            "id": f"{parva}.{adhyaya}.{verse}",
            "parva": parva,
            "parva_name": name,
            "adhyaya": adhyaya,
            "verse": verse,
            "found": True,
            "path": str(vpath),
            "exists": _exists(vpath),
            "bytes": e.get("bytes"),
            "sha256": e.get("sha256"),
            "source_url": e.get("source_url"),
            "combined_adhyaya_path": str(cpath) if cpath else None,
            "combined_adhyaya_exists": bool(cpath and _exists(cpath)),
            "combined_adhyaya_duration": ce.get("duration") if ce else None,
            "combined_verse_range": [ce.get("verse_start"), ce.get("verse_end")] if ce else None,
        }

    e = adh_entries.get(adhyaya)
    if e is None:
        return {"kind": "adhyaya", "parva": parva, "adhyaya": adhyaya,
                "found": False, "error": "not in adhyaya manifest"}
    cpath = cbase / e["path"]
    return {
        "kind": "adhyaya",
        "id": f"{parva}.{adhyaya}",
        "parva": parva,
        "parva_name": name,
        "adhyaya": adhyaya,
        "found": True,
        "path": str(cpath),
        "exists": _exists(cpath),
        "verse_start": e.get("verse_start"),
        "verse_end": e.get("verse_end"),
        "verse_count": e.get("verse_count"),
        "duration": e.get("duration"),
        "bytes": e.get("bytes"),
        "sha256": e.get("sha256"),
        "audio_dir": str(audio_dir / str(adhyaya)),
    }


def show(result: dict) -> None:
    kind = result.get("kind")
    if kind == "parva_summary":
        print(f"Parva {result['parva']} — {result['parva_name']}")
        print(f"  verses: {result['verses']} (expected {result['expected_verses']}), "
              f"manifest complete={result['verse_manifest_complete']}")
        print(f"  adhyayas: {result['adhyayas']} combined "
              f"(expected {result['expected_adhyayas']}), "
              f"manifest complete={result['adhyaya_manifest_complete']}")
        print(f"  audio duration: {_fmt_dur(result['total_duration'])} "
              f"({result['total_duration']} s)")
        print(f"  combined bytes: {result['total_bytes']:,}")
        print(f"  audio dir: {result['audio_dir']}")
        print(f"  combined dir: {result['combined_dir']}")
        if result.get("missing_adhyayas"):
            print(f"  missing adhyayas: {result['missing_adhyayas']}")
        return
    if not result.get("found"):
        print(f"not found: {result.get('error')}", file=sys.stderr)
        return
    if kind == "adhyaya":
        print(f"{result['id']}  verses {result['verse_start']}–{result['verse_end']} "
              f"({result['verse_count']} verses)  duration {_fmt_dur(result['duration'])}")
        print(f"  combined: {result['path']}  ({result['bytes']:,} B, exists={result['exists']})")
        print(f"  per-verse dir: {result['audio_dir']}")
        return
    print(f"{result['id']}  verse file: {result['path']}  "
          f"({result['bytes']:,} B, exists={result['exists']})")
    if result.get("combined_adhyaya_path"):
        print(f"  adhyaya {result['adhyaya']} combined: {result['combined_adhyaya_path']} "
              f"({_fmt_dur(result['combined_adhyaya_duration'])}, exists={result['combined_adhyaya_exists']})")
    if result.get("source_url"):
        print(f"  source: {result['source_url']}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--parva", type=int, required=True)
    ap.add_argument("--adhyaya", type=int, default=None)
    ap.add_argument("--verse", type=int, default=None)
    ap.add_argument("--summary", action="store_true",
                    help="summary for the whole parva (default when --adhyaya omitted)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--play", action="store_true", help="open the resolved file in ffplay/mpv")
    args = ap.parse_args()
    if args.parva not in parva_io.PARVA_MAP:
        print(f"unknown parva {args.parva}", file=sys.stderr)
        return 2
    if args.verse is not None and args.adhyaya is None:
        print("--verse requires --adhyaya", file=sys.stderr)
        return 2
    if args.summary and args.adhyaya is not None:
        print("--summary cannot be combined with --adhyaya", file=sys.stderr)
        return 2
    adh = args.adhyaya if not args.summary else None
    result = resolve(args.parva, adh, args.verse)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        show(result)
    if not (result.get("found", True) and result.get("exists", True)):
        return 1
    if args.play:
        path = result.get("path")
        player = shutil.which("ffplay") or shutil.which("mpv")
        if not player:
            print("no ffplay/mpv found; file left at:", path, file=sys.stderr)
            return 0
        if player.endswith("ffplay"):
            subprocess.run([player, "-autoexit", "-nodisp", "-loglevel", "quiet", path])
        else:
            subprocess.run([player, "--no-video", path])
    return 0


if __name__ == "__main__":
    sys.exit(main())
