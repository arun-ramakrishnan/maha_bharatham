#!/usr/bin/env python3
"""Repair OCR slice verse-marker digit misreads for one parva.

Diagnosis/repair companion to `attach_sanskrit.py` (see
doc/procedures/parva_parse.md §4.6). Re-parses the even-page OCR slices with
the current attach parser, aligns the segment sequence per adhyaya to the
store's expected verse sequence, and proposes marker repairs for segments
whose printed marker digit string disagrees with their narrative position
(the classic `१→५` class: vv. 1/11/31 read as 5/15/35, dropped digits, …).

Safety properties:
  - Dry-run by default; `--apply` required to write.
  - Every proposed edit is anchor-validated in the slice text (the segment's
    own opening text must precede a marker with exactly the read digit).
  - Permutation clusters (a consecutive group whose marker set equals its
    correct set — out-of-order but correctly numbered segments) are skipped
    and reported, never "repaired".
  - Recension divergences and other alignment anomalies surface as
    missing/extra reports for manual handling; this tool never guesses them.
  - `--apply` backs up each touched slice (`_pre_marker_repair_<date>_*`),
    rewrites only the marker digit spans, nulls the wrong-target store
    cells (so a following attach re-fills them from the true segments), and
    logs `_store_repairs_<date>_parva<N>_markers.json` in the OCR dir.

Also reports corrupt-marker glyphs the segment parser cannot see at all
(`॥I ७४ ॥`, mixed Devanagari/latin digits like `॥ १9 ॥`) — report-only;
fix those in the slice by hand (procedure §4.6 step 4), null any store cell
that absorbed the merged text, and re-run attach.

Usage:
  .venv/bin/python3 helpers/repair_slice_markers.py --parva 4            # dry-run plan
  .venv/bin/python3 helpers/repair_slice_markers.py --parva 4 --apply    # slice edits + DB nulls
  .venv/bin/python3 helpers/attach_sanskrit.py --parva 4                 # re-fill NULLs
  .venv/bin/python3 helpers/ingest_check.py                              # census again
"""
import argparse
import collections
import datetime
import json
import pathlib
import re
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import duckdb

import parva_io
from attach_sanskrit import VERSE_MARK, build_page_map, parse_slice

DEVN = str.maketrans('0123456789', '०१२३४५६७८९')
ATOL = str.maketrans('०१२३४५६७८९', '0123456789')
CORRUPT_I = re.compile(r"॥\s*I\s*[०-९]+\s*॥")
CORRUPT_MIXED = re.compile(r"॥\s*(?:[०-९]+[0-9]|[0-9][०-९]+)\s*॥")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--parva', type=int, required=True)
    ap.add_argument('--apply', action='store_true', help='write slice edits + null wrong targets')
    ap.add_argument('--date', default=datetime.date.today().strftime('%Y%m%d'))
    args = ap.parse_args()

    _short, parva_dir, _legacy = parva_io.parva_info(args.parva)
    md = parva_io.md_path(args.parva, parva_dir)
    ocr = parva_io.ocr_dir(args.parva, parva_dir)

    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    exp = {}
    for adh, verse in con.execute(
            "SELECT adhyaya, verse FROM shlokas WHERE parva=? ORDER BY adhyaya, verse",
            [args.parva]).fetchall():
        exp.setdefault(adh, []).append(verse)
    nulls = {(a, v) for a, v in con.execute(
        "SELECT adhyaya, verse FROM shlokas WHERE parva=? AND sanskrit IS NULL",
        [args.parva]).fetchall()}
    con.close()

    pm = build_page_map(md)
    segs = []
    for f in sorted(ocr.glob('even_*.txt')):
        for page, adh, verse, seg in parse_slice(f.read_text(encoding='utf-8'), pm):
            segs.append((adh, verse, page, f.name, seg))
    byadh = collections.defaultdict(list)
    for s in segs:
        byadh[s[0]].append(s)

    subs, missing, extras = [], [], []
    for adh in sorted(exp):
        E = exp[adh]
        S = byadh.get(adh, [])
        i = j = 0
        while i < len(S) and j < len(E):
            if S[i][1] == E[j]:
                i += 1; j += 1
            elif j + 1 < len(E) and S[i][1] == E[j + 1]:
                missing.append((adh, E[j])); j += 1
            else:
                subs.append({'adh': adh, 'correct': E[j], 'marker': S[i][1],
                             'page': S[i][2], 'file': S[i][3], 'seg': S[i][4]})
                i += 1; j += 1
        while j < len(E):
            missing.append((adh, E[j])); j += 1
        while i < len(S):
            extras.append((adh, S[i][1], S[i][2], S[i][3])); i += 1
    for adh in sorted(set(byadh) - set(exp)):
        for s in byadh[adh]:
            extras.append((adh, s[1], s[2], s[3]))

    # Skip permutation clusters (out-of-order, correctly numbered segments).
    skip_ids = set()
    subs_sorted = sorted(subs, key=lambda r: (r['adh'], r['correct']))
    k = 0
    while k < len(subs_sorted):
        grp = [subs_sorted[k]]
        while (k + len(grp) < len(subs_sorted)
               and subs_sorted[k + len(grp)]['adh'] == grp[0]['adh']
               and subs_sorted[k + len(grp)]['correct'] == grp[-1]['correct'] + 1):
            grp.append(subs_sorted[k + len(grp)])
        if len(grp) > 1 and {g['marker'] for g in grp} == {g['correct'] for g in grp}:
            for g in grp:
                skip_ids.add(id(g))
            print('SKIP permutation cluster',
                  [(g['adh'], g['correct'], g['marker']) for g in grp])
        k += len(grp)
    repairs = [r for r in subs_sorted if id(r) not in skip_ids]
    print('subs total', len(subs), 'repairs proposed', len(repairs),
          'missing_no_segment', len(missing), missing)
    print('extras', len(extras), extras[:10])
    notnull = [r for r in repairs if (r['adh'], r['correct']) not in nulls]
    print('repairs whose correct verse is NOT currently null:',
          [(r['adh'], r['correct'], r['marker']) for r in notnull])

    # Corrupt marker glyphs invisible to the segment parser (report-only).
    corrupt = []
    for f in sorted(ocr.glob('even_*.txt')):
        t = f.read_text(encoding='utf-8')
        for pat in (CORRUPT_I, CORRUPT_MIXED):
            for m in pat.finditer(t):
                corrupt.append({'file': f.name, 'marker': m.group(0),
                                  'context': t[max(0, m.start() - 45):m.start()]})
    print('corrupt-marker glyphs (report-only):', len(corrupt))
    for c in corrupt:
        print(' CORRUPT', c['file'], repr(c['marker']), '::', repr(c['context'][-45:]))

    # Anchor-validate every proposed digit edit before touching anything.
    texts = {}
    plans = []  # (repair, file, digit_start, digit_end, correct_devanagari)
    failures = []
    for r in repairs:
        if r['file'] not in texts:
            texts[r['file']] = (ocr / r['file']).read_text(encoding='utf-8')
        t = texts[r['file']]
        idx = t.find(r['seg'][:40])
        anchor_off = 0
        if idx < 0:  # segment joined from a previous line's trailing text
            idx = t.find(r['seg'][10:45])
            anchor_off = 10
            if idx < 0:
                failures.append((r['adh'], r['correct'], r['marker'], 'anchor_not_found', r['seg'][:45]))
                continue
            idx -= anchor_off
        m = VERSE_MARK.search(t, idx + anchor_off)
        if not m:
            failures.append((r['adh'], r['correct'], r['marker'], 'no_marker_after_anchor'))
            continue
        got = int(m.group(1).translate(ATOL))
        if got != r['marker']:
            failures.append((r['adh'], r['correct'], r['marker'], f'marker_mismatch got={got}', m.group(0)))
            continue
        plans.append((r, r['file'], m.start(1), m.end(1), str(r['correct']).translate(DEVN)))
    print('validated plans', len(plans), 'failures', len(failures))
    for f in failures:
        print('FAIL', f)
    if failures:
        print('ABORT: anchor validation failures — no writes')
        return 1
    if not args.apply:
        print('DRY-RUN: no writes')
        return 0

    byfile = collections.defaultdict(list)
    for plan in plans:
        byfile[plan[1]].append(plan)
    applied = []
    for fname, pls in byfile.items():
        p = ocr / fname
        bak = ocr / f'_pre_marker_repair_{args.date}_{fname}.txt'
        if not bak.exists():
            shutil.copy(p, bak)
        t = p.read_text(encoding='utf-8')
        for r, _f, ds, de, dev in sorted(pls, key=lambda x: -x[2]):
            assert t[ds:de] == str(r['marker']).translate(DEVN), (fname, r)
            t = t[:ds] + dev + t[de:]
            applied.append({'adh': r['adh'], 'correct': r['correct'], 'marker_was': r['marker'],
                            'page': r['page'], 'file': fname})
        p.write_text(t, encoding='utf-8')
    print('slice edits applied', len(applied), 'files', len(byfile))

    con = duckdb.connect(str(parva_io.SHLOKAS_DB))
    nulled = []
    for r in repairs:
        if r['marker'] in exp.get(r['adh'], []):
            con.execute("UPDATE shlokas SET sanskrit=NULL WHERE parva=? AND adhyaya=? AND verse=? "
                        "AND sanskrit IS NOT NULL", [args.parva, r['adh'], r['marker']])
            nulled.append([r['adh'], r['marker']])
    con.commit(); con.close()
    print('wrong-target cells nulled', len(nulled))

    log = {'date': args.date, 'parva': args.parva, 'kind': 'slice-marker-digit-repair',
           'repairs': applied, 'nulled_wrong_targets': nulled,
           'missing_no_segment_after_alignment': missing,
           'corrupt_marker_glyphs_reported': corrupt}
    (ocr / f'_store_repairs_{args.date}_parva{args.parva}_markers.json').write_text(
        json.dumps(log, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(f'logged _store_repairs_{args.date}_parva{args.parva}_markers.json')
    print('next: helpers/attach_sanskrit.py --parva', args.parva, 'then helpers/ingest_check.py')
    return 0


if __name__ == '__main__':
    sys.exit(main())
