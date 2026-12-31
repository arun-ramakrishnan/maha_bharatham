#!/usr/bin/env python3
"""Optimized in-process resonance retrieval (same hit semantics as pass.py).

Optimizations vs pass.py (subprocess per query):
- One process: no per-query Python startup / DuckDB attach.
- sana universe (keylist, V, rows) loaded once and cached.
- Shared read-only DuckDB connections (close() neutralized).
- Embed cache keyed by exact text, shared between sana+katha modules;
  storyline query text is identical for both legs -> one embed serves both.
- Shorter query texts (1200 chars vs 1800/1100) for both views.
- apparatus note skipped (printed context only; not part of recorded hits).
Sequential by design: the bge embed server serializes anyway, and shared
DuckDB connections are not thread-safe.

Usage: fast_pass.py --parva N --stems-file F [--out-dir D]
Writes sana_/katha_ json + digest_ txt in the same format as pass.py.
"""
import argparse
import concurrent.futures as cf
import contextlib
import io
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path('/home/arun/Research/sanathanam')
sys.path.insert(0, str(ROOT / 'helpers'))
import duckdb  # noqa: E402
import numpy as np  # noqa: E402
import requests  # noqa: E402
import sana_query as SQ  # noqa: E402
import katha_query as KQ  # noqa: E402

PARVA_NAME = {1: 'Adi_Parva', 2: 'Sabha_Parva', 3: 'Vana_Parva', 4: 'Virata_Parva', 5: 'Udyoga_Parva', 6: 'Bhishma_Parva'}
TOPK = 14
SNIP = 210
QCHAR = 1200
SANA_HIT = re.compile(r'^\[(\d+)\.(\d+)\.(\d+)\] sim=([\d.]+) rrf=([\d.]+)\n  EN: (.*)\n  SK: (.*)$', re.M)
KATHA_HIT = re.compile(r'^\[([^\]]*)\] (sim=[\d.]+|lex) rrf=([\d.]+)  (\S+)\n  (.*)\n  (.*)\n', re.M)
KIND_PREFIX = re.compile(r'^\[[^\]]+\]\s*')


def clean(s):
    s = re.sub(r'\*\*\[[\d.]+\]\*\*\s*', '', s)
    s = re.sub(r'_Vaiśampāyana spoke:_\s*', '', s)
    s = re.sub(r'_†_\s*', ' † ', s)
    return ' '.join(s.split())


def fm(text, key):
    return re.search(rf'^{key}: (.+)$', text, re.M).group(1).strip()


class _Shared:
    def __init__(self, conn):
        self._c = conn

    def execute(self, *a, **k):
        return self._c.execute(*a, **k)

    def __getattr__(self, n):
        return getattr(self._c, n)

    def close(self):
        pass


_embed_cache = {}
_orig_sq_embed = SQ.embed_http
_orig_kq_embed = KQ.embed_http
# Load-balance embed POSTs across both bge servers (:8734 -t3 untouched,
# :8736 -t2 added 2026-12-25). Same model+quant -> identical vectors, and the
# cache above is keyed by text only, so which server computed a vector is
# irrelevant. Subagent lanes never embed; this host-side rotation is the only
# balancing point.
import threading
EMBED_URLS = [SQ.HTTP_URL]
_embed_rr = [0]
_embed_rr_lock = threading.Lock()


def _next_embed_url():
    with _embed_rr_lock:
        url = EMBED_URLS[_embed_rr[0] % len(EMBED_URLS)]
        _embed_rr[0] += 1
        return url


def _cached_embed(orig):
    def f(texts):
        misses = [t for t in dict.fromkeys(texts) if t not in _embed_cache]
        if misses:
            # Per-text POSTs in parallel (findata precedent: multi-input batches
            # are 4.5x slower in llama.cpp; 2-way parallel clients gave 1.43x
            # with identical vectors, Dec-22 local benchmark). Each server has
            # -np 2 slots, so 4 client threads = full occupancy of both.
            def _post_one(t):
                # Per-thread request (module SESSIONs are shared/global in the
                # query modules; a fresh post per thread avoids sharing session
                # state). Same payload as SQ/KQ embed_http, URL round-robins
                # across EMBED_URLS.
                r = requests.post(_next_embed_url(), json={'input': [t]}, timeout=300)
                r.raise_for_status()
                return np.array(r.json()['data'][0]['embedding'], dtype=np.float32)
            with cf.ThreadPoolExecutor(max_workers=4) as ex:
                vecs = list(ex.map(_post_one, misses))
            for t, v in zip(misses, vecs):
                _embed_cache[t] = v
        return [_embed_cache[t] for t in texts]
    return f


def install_caches():
    SQ.embed_http = _cached_embed(_orig_sq_embed)
    KQ.embed_http = _cached_embed(_orig_kq_embed)
    sana_conn = _Shared(duckdb.connect(str(SQ._db_path), read_only=True))
    katha_conn = _Shared(duckdb.connect(str(KQ.KATHA_DB), read_only=True))
    SQ.db_connect = lambda: sana_conn
    KQ.db_connect = lambda: katha_conn
    _orig_load = SQ._load_universe
    cache = {}

    def cached_load(db):
        if 'u' not in cache:
            cache['u'] = _orig_load(db)
        return cache['u']
    SQ._load_universe = cached_load


ALIASES = True


def sana_query(q):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        SQ.cmd_semantic(q, TOPK, rrf=True, aliases=ALIASES, chunks=True, wlex=None, apparatus=False)
    out = buf.getvalue()
    return [{'ref': f'{m[1]}.{m[2]}.{m[3]}', 'p': int(m[1]), 'a': int(m[2]), 'v': int(m[3]),
             'sim': float(m[4]), 'rrf': float(m[5]), 'en': clean(m[6]), 'sk': ' '.join(m[7].split())}
            for m in SANA_HIT.finditer(out)]


def katha_query(q, parva):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        KQ.cmd_semantic(q, TOPK, parva, KQ.WLEX)
    out = buf.getvalue()
    return [{'vr': m[1], 'sim': float(m[2][4:]) if m[2].startswith('sim=') else None,
             'rrf': float(m[3]), 'file': m[4].rsplit('/', 1)[-1],
             'heading': KIND_PREFIX.sub('', m[5].strip()), 'snip': m[6].strip()}
            for m in KATHA_HIT.finditer(out)]


def one(f, parva, outdir):
    t0 = time.time()
    t = f.read_text(encoding='utf-8')
    adh, lo, hi = int(fm(t, 'adhyaya')), int(fm(t, 'verse_start')), int(fm(t, 'verse_end'))
    story = clean(t.split('## Storyline', 1)[1].split('\n## ', 1)[0])
    vers = ' '.join(clean(m.group(1)) for m in re.finditer(r'^\*\*Translation:?\*\*:?\s*(.+)$', t, re.M))
    q1, q2 = story[:QCHAR], vers[:QCHAR]
    hits = {}
    views = [('s', q1)] if NO_VERSE else [('s', q1), ('v', q2)]
    for tag, q in views:
        for h in sana_query(q):
            hits.setdefault(h['ref'], dict(h, views=''))['views'] += tag
    srows = sorted(hits.values(), key=lambda h: -h['sim'])
    for h in srows:
        if h['a'] == adh and lo <= h['v'] <= hi:
            h['kind'] = 'self'
        elif h['a'] == adh and h['v'] < lo:
            h['kind'] = 'before'
        elif h['a'] == adh and h['v'] > hi:
            h['kind'] = 'after'
        else:
            h['kind'] = 'p3'
    krows = katha_query(q1, parva)
    for h in krows:
        h['kind'] = 'self' if h['file'] == f.name else 'other'
    (outdir / f'sana_{f.stem}.json').write_text(json.dumps(
        {'file': f.name, 'adh': adh, 'lo': lo, 'hi': hi, 'q1': q1, 'q2': q2, 'hits': srows},
        ensure_ascii=False, indent=1), encoding='utf-8')
    (outdir / f'katha_{f.stem}.json').write_text(json.dumps(
        {'file': f.name, 'adh': adh, 'lo': lo, 'hi': hi, 'q': q1, 'hits': krows},
        ensure_ascii=False, indent=1), encoding='utf-8')
    near = [h for h in srows if h['kind'] != 'p3']
    cross = [h for h in srows if h['kind'] == 'p3'][:24]
    with (outdir / f'digest_{f.stem}.txt').open('w', encoding='utf-8') as fh:
        fh.write(f'=== {f.name} ({parva}.{adh}.{lo}–{hi}) sana hits={len(srows)} near={len(near)} '
                 f'cross={sum(h["kind"] == "p3" for h in srows)} katha hits={len(krows)}\n')
        fh.write('--- SANA (near, then cross by sim) ---\n')
        for h in near + cross:
            fh.write(f"[{h['kind']:6}] {h['ref']:8} {h['sim']:.3f} {h['views']:<2} {h['en'][:SNIP]}\n")
        fh.write('--- KATHA (nonself) ---\n')
        for h in krows:
            if h['kind'] == 'self':
                continue
            sim = f"{h['sim']:.3f}" if h['sim'] is not None else 'lex '
            fh.write(f"[other] {sim} {h['file']} § {h['heading']} [{h['vr']}]\n"
                     f"        {h['snip'][:SNIP]}\n")
    return f.name, len(srows), len(krows), time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--parva', type=int, default=3, choices=(1, 2, 3, 4, 5, 6))
    ap.add_argument('--stems-file', required=True)
    ap.add_argument('--out-dir', default='/mnt/data/tmp/opencode/resonances_vana')
    ap.add_argument('--qchar', type=int, default=1200)
    ap.add_argument('--no-verse-view', action='store_true')
    ap.add_argument('--no-aliases', action='store_true')
    args = ap.parse_args()
    global QCHAR, NO_VERSE, ALIASES
    QCHAR = args.qchar
    NO_VERSE = args.no_verse_view
    ALIASES = not args.no_aliases
    SQ.PARVA = args.parva
    SQ._db_path = SQ.parva_io.SHLOKAS_DB
    install_caches()
    outdir = Path(args.out_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    wanted = set(Path(args.stems_file).read_text(encoding='utf-8').split())
    files = [f for f in sorted((ROOT / f'Parvas/{PARVA_NAME[args.parva]}/stories').glob('*.md')) if f.stem in wanted]
    t_start = time.time()
    for f in files:
        name, ns, nk, sec = one(f, args.parva, outdir)
        print(f'{name} sana={ns} katha={nk} {sec:.0f}s', flush=True)
    print(f'DONE {len(files)} files in {time.time() - t_start:.0f}s', flush=True)


if __name__ == '__main__':
    main()
