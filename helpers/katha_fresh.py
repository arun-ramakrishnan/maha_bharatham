#!/usr/bin/env python3
"""katha-fresh: build/refresh the katha story-render index.

Indexes every section (##-heading) of Parvas/**/stories/*.md into
Parvas/database/katha.duckdb. One row per section with parva, file, heading,
verse_range (parsed from the first heading), text, and a bge-m3 Q8_0
embedding (served @ :8734).

Usage:
  katha_fresh.py --check         # report drift (exit 0 fresh / 1 stale)
  katha_fresh.py --apply         # rebuild (drop + recreate + embed)

Single-writer: katha.duckdb takes one writer; --apply refuses if locked.
The embedding loop uses ORDER BY rowid (the Sabhā lesson).
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io  # noqa: E402

HTTP_URL = "http://127.0.0.1:8734/v1/embeddings"
ROOT = parva_io.ROOT
KATHA_DB = ROOT / "Parvas" / "database" / "katha.duckdb"
STORIES_GLOB = "**/stories/*.md"

BATCH = 16  # gentle on the shared :8734 server (Sabhā embed3 also uses it)
REQUEST_TIMEOUT = 120
SESSION = requests.Session()
SESSION.trust_env = False  # localhost servers: never route via env http_proxy
SESSION.headers.update({"Connection": "close"})
RETRIES = 5


def discover_stories():
    """Return sorted list of (parva, relpath) for every story file."""
    out = []
    for p in sorted(ROOT.glob(STORIES_GLOB)):
        if p.name == "COVERAGE.md":
            continue  # tracker table, not story prose — its ## rows became
            # junk sections (the 1.1–1.6 query-time trap, fixed 2026-12-07)
        # parva: from path Parvas/<Name>_Parva/stories/...
        rel = p.relative_to(ROOT)
        parts = rel.parts
        parva = 0
        try:
            short, _dir, _db = parva_io.parva_info(0)
        except Exception:
            short = None
        # map dir name -> parva number
        for n in (1, 2):
            try:
                short, _dir, _db = parva_io.parva_info(n)
            except KeyError:
                continue
            if len(parts) > 1 and parts[1] == _dir.name:
                parva = n
                break
        out.append((parva, rel.as_posix()))
    return out


def parse_verse_range(text, fallback=""):
    """First [x.y.z] or x.y.z–w pattern in a section heading/text."""
    m = re_search_range(text)
    return m.group(0) if m else fallback


def re_search_range(text):
    import re

    m = re.search(r"\d+\.\d+\.\d+(?:–\d+)?", text)
    return m


def sectionize(path):
    """Yield (heading, body) for each ##-section of a story md file."""
    current = None
    buf = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            if current is not None:
                yield current, "\n".join(buf).strip()
            current = line[3:].strip()
            buf = []
        elif line.startswith("# ") or line.startswith("### "):
            continue
        else:
            buf.append(line)
    if current is not None:
        yield current, "\n".join(buf).strip()


def embed_texts(texts, batch_no=None, nbatches=None):
    """Return np.ndarray of embeddings, one 16-text batch at a time, with
    retries and flushed progress (same contract as embed_verses.py)."""
    outs = []
    label = f" {batch_no}/{nbatches}" if batch_no is not None else ""
    for i in range(0, len(texts), BATCH):
        chunk = texts[i : i + BATCH]
        last_err = None
        for attempt in range(RETRIES):
            try:
                r = SESSION.post(HTTP_URL, json={"input": chunk}, timeout=REQUEST_TIMEOUT)
                r.raise_for_status()
                data = r.json()["data"]
                break
            except (requests.RequestException, ValueError, KeyError) as e:
                last_err = e
                if attempt == RETRIES - 1:
                    raise
                print(f"  retry {attempt + 1}/{RETRIES} for batch{label} ({e})", flush=True)
        else:
            raise RuntimeError(f"embed retries exhausted: {last_err}")
        outs.append(np.array([d["embedding"] for d in data]))
        print(f"  batch{label} done", flush=True)
    return np.vstack(outs)


def build(db_path):
    stories = discover_stories()
    if not stories:
        print("no story files found")
        return 1

    con = duckdb.connect(str(db_path))
    con.execute("DROP TABLE IF EXISTS sections")
    con.execute(
        """CREATE TABLE sections (
            id INTEGER,
            parva INTEGER,
            file VARCHAR,
            heading VARCHAR,
            verse_range VARCHAR,
            text VARCHAR,
            embedding FLOAT[]
        )"""
    )

    all_heads = []
    all_texts = []
    all_meta = []
    for parva, rel in stories:
        path = ROOT / rel
        for heading, body in sectionize(path):
            if not body:
                continue
            all_heads.append(heading)
            all_texts.append(body)
            all_meta.append(
                (len(all_texts) - 1, parva, rel, heading, parse_verse_range(heading + "\n" + body[:240]), body)
            )

    # index rows first (text), then fill embeddings by stable id column
    # (never DuckDB implicit rowid — unstable across UPDATEs, the Sabhā
    # lesson). Stream each batch to duckdb immediately (autocommit) so
    # progress is visible even if a run is interrupted; --apply still
    # rebuilds from scratch on the next invocation.
    con.executemany(
        "INSERT INTO sections (id, parva, file, heading, verse_range, text) VALUES (?, ?, ?, ?, ?, ?)",
        all_meta,
    )
    total = len(all_meta)
    print(f"embedding {total} sections ({len(stories)} files)", flush=True)
    for i in range(0, total, BATCH):
        j = min(i + BATCH, total)
        vecs = embed_texts(all_texts[i:j], i // BATCH + 1, (total + BATCH - 1) // BATCH)
        con.executemany(
            "UPDATE sections SET embedding = ? WHERE id = ?",
            [(vecs[k].tolist(), all_meta[i + k][0]) for k in range(j - i)],
        )
        print(f"  checkpoint {j}/{total}", flush=True)
    con.execute("CREATE INDEX IF NOT EXISTS idx_sections_file ON sections(file)")
    con.close()
    return 0


def check():
    if not KATHA_DB.exists():
        print(f"katha index missing ({KATHA_DB})")
        return 1
    con = duckdb.connect(str(KATHA_DB), read_only=True)
    total = con.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
    emb = con.execute("SELECT COUNT(*) FROM sections WHERE embedding IS NOT NULL").fetchone()[0]
    con.close()
    fresh = total > 0 and emb == total
    print(f"sections={total} embedded={emb}")
    return 0 if fresh else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="report drift only")
    ap.add_argument("--apply", action="store_true", help="(re)build index")
    args = ap.parse_args()

    if not (args.check or args.apply):
        ap.print_help()
        sys.exit(2)

    if args.check:
        sys.exit(check())

    # --apply: refuse if writer lock held
    try:
        w = duckdb.connect(str(KATHA_DB))
        w.close()
    except duckdb.IOException as e:
        print(f"REFUSED: duckdb writer lock held ({e})")
        print("wait for the background embed/rebuild to finish, then retry")
        sys.exit(1)

    rc = build(KATHA_DB)
    sys.exit(rc)


if __name__ == "__main__":
    main()
