#!/usr/bin/env python3
"""Refresh / verify the 'Embedding-confirmed resonances' sections of story
renders against the CURRENT (full-text) verse vectors.

Background: every resonance sim quoted in the renders was computed while
shlokas.english was still truncated (first-printed-line bug, fixed
2026-12-07). Probe embeddings don't change (same text, same model), but the
store vectors they were ranked against do — so all 51 sections need a
re-rank pass after the re-embed chain.

Modes:
  --verify FILE|all   report only: for each quoted fragment (>=6 words) and
                      cited verse, show new sim + the cited verse's new rank;
                      flag echoes that fall apart. No file is modified.
  --rewrite FILE      replace the section with freshly computed echoes
                      (manual per-file pass; the analytical labels are
                      hand-carried, not machine-generated).

Usage:
  .venv/bin/python3 helpers/resonance_refresh.py --verify all
  .venv/bin/python3 helpers/resonance_refresh.py --verify Parvas/Adi_Parva/stories/pauloma_1_6_1-14.md
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import parva_io  # noqa: E402

import duckdb  # noqa: E402
import numpy as np  # noqa: E402
import requests  # noqa: E402

SECTION = "**Embedding-confirmed resonances:**"
URL = "http://127.0.0.1:8734/v1/embeddings"
PORT_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
# quoted fragments long enough to be a semantic probe (not verse numbers etc.)
QUOTE_RE = re.compile(r"[“\"]([^“”]{40,})[”\"]")
SESSION = requests.Session()
SESSION.trust_env = False  # localhost must never route through the harness proxy


def embed(texts, retries=5):
    for attempt in range(retries):
        try:
            r = SESSION.post(URL, json={"input": texts, "model": "bge"}, timeout=120)
            r.raise_for_status()
            return [np.asarray(d["embedding"], dtype="float32") for d in r.json()["data"]]
        except Exception:
            if attempt == retries - 1:
                raise
            import time

            time.sleep(2 * (attempt + 1))


def load_store():
    con = duckdb.connect(str(parva_io.SHLOKAS_DB), read_only=True)
    rows = con.execute(
        "SELECT parva, adhyaya, verse, english FROM shlokas WHERE embedding IS NOT NULL "
        "ORDER BY parva, adhyaya, verse"
    ).fetchall()
    embs = con.execute(
        "SELECT embedding FROM shlokas WHERE embedding IS NOT NULL "
        "ORDER BY parva, adhyaya, verse"
    ).fetchall()
    con.close()
    V = np.vstack([np.asarray(e[0], dtype="float32") for e in embs])
    V = V / np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-9)
    return rows, V


def rank(probe_vec, V):
    qn = probe_vec / max(float(np.linalg.norm(probe_vec)), 1e-9)
    return V @ qn


def cited_rank_sim(key, sims, rows):
    idx = {
        (r[0], r[1], r[2]): i
        for i, r in enumerate(rows)
        if (r[0], r[1], r[2]) == key
    }
    if not idx:
        return None, None
    i = idx[key]
    order = np.argsort(-sims)
    return float(sims[i]), int(np.where(order == i)[0][0]) + 1


HEAD_RE = re.compile(
    r"(?m)^(?:#{1,6}\s+\*?Embedding-confirmed resonances[^\n]*|\*\*Embedding-confirmed resonances:\*\*.*)$"
)


def section_text(text):
    """Resonance section body, matching both the markdown-header form
    (## / ### Embedding-confirmed resonances…) and the inline-bold form."""
    m = HEAD_RE.search(text)
    if not m:
        return None
    tail = text[m.end():]
    cuts = []
    h = re.search(r"(?m)^#{1,6}\s+\S", tail)
    if h:
        cuts.append(h.start())
    f = re.search(r"(?m)^---\s*$", tail)
    if f:
        cuts.append(f.start())
    return tail[: min(cuts)] if cuts else tail


def verify_file(path, rows, V):
    text = Path(path).read_text()
    sec = section_text(text)
    if sec is None:
        return None
    quotes = QUOTE_RE.findall(sec)
    keys = {tuple(int(x) for x in m.groups()) for m in PORT_RE.finditer(sec)}
    out = [f"--- {path}"]
    if quotes:
        vecs = embed(quotes)
        for q, qv in zip(quotes, vecs):
            sims = rank(qv, V)
            top = int(np.argmax(sims))
            tp, ta, tv = rows[top][:3]
            out.append(
                f"  probe {q[:60]!r}… -> top [{tp}.{ta}.{tv}] sim={sims[top]:.3f}"
            )
    for key in sorted(keys):
        row = next((r for r in rows if (r[0], r[1], r[2]) == key), None)
        if row is None:
            out.append(f"  cited [{key[0]}.{key[1]}.{key[2]}] not embedded (NULL vector)")
            continue
        vecs = embed([row[3]])
        sims = rank(vecs[0], V)
        s, rk = cited_rank_sim(key, sims, rows)
        out.append(
            f"  cited [{key[0]}.{key[1]}.{key[2]}] self-sim={s:.3f} store-rank=#{rk}"
        )
    return "\n".join(out)


TRANSLATION_RE = re.compile(r"(?m)^\*\*Translation:\*\*\s*(.+)$")
VERSE_HDR_RE = re.compile(r"(?m)^##\s+(\d+)\.(\d+)\.(\d+)\s")


def pick_fragment(sentence, max_words=28):
    sentence = re.sub(r"^\*\*\[\d+\.\d+\.\d+\]\*\*\s*", "", sentence)
    words = sentence.split()
    if len(words) > max_words:
        sentence = " ".join(words[:max_words]) + "…"
    return sentence.strip().strip('"“”')


def verse_probes(text, min_words=8):
    """(p, a, v, fragment) per verse block: longest translation sentence."""
    out = []
    for m in TRANSLATION_RE.finditer(text):
        line = m.group(1)
        sents = re.split(r"(?<=[.!?])\s+", line)
        best = max(sents, key=lambda s: len(s.split()), default="")
        if len(best.split()) < min_words:
            continue
        hdr = None
        for hm in VERSE_HDR_RE.finditer(text, 0, m.start()):
            hdr = hm
        if hdr is None:
            continue
        p, a, v = (int(x) for x in hdr.groups())
        out.append((p, a, v, pick_fragment(best)))
    return out


def best_sentence(txt, probe_vec, V, rows, idx):
    sents = [s for s in re.split(r"(?<=[.!?])\s+", txt) if len(s.split()) >= 5]
    if not sents:
        return txt[:120].strip(), None
    vecs = embed(sents)
    sims = [float(np.dot(V[idx], v / max(float(np.linalg.norm(v)), 1e-9))) for v in vecs]
    i = int(np.argmax(sims))
    return pick_fragment(sents[i]), sims[i]


def rewrite_file(path, rows, V, min_sim=0.35, max_probes=12, topn=5):
    text = Path(path).read_text()
    probes = verse_probes(text)[:max_probes]
    if not probes:
        print("no translation fragments found")
        return 1
    m = HEAD_RE.search(text)
    if not m:
        print("no resonance section header found — nothing to replace")
        return 1
    vecs = embed([p[3] for p in probes])
    lines = ["**Embedding-confirmed resonances:**", ""]
    for pi, ((p, a, v, frag), qv) in enumerate(zip(probes, vecs)):
        sims = rank(qv, V)
        order = np.argsort(-sims)
        alts = [
            int(i) for i in order
            if (rows[i][0], rows[i][1], rows[i][2]) != (p, a, v)
            and sims[i] >= min_sim
        ][:topn]
        if not alts:
            continue
        echo = alts[0]
        er, ea, ev, etxt = rows[echo]
        efrag, es = best_sentence(etxt, qv, V, rows, echo)
        s = float(sims[echo])
        lines.append(
            f"- {er}.{ea}.{ev} (sim {s:.3f}) — \"{efrag}\""
        )
        for alt in alts[1:]:
            ar, aa, av, atxt = rows[alt]
            afrag, _ = best_sentence(atxt, qv, V, rows, alt)
            print(
                f"  alt for [{p}.{a}.{v}]: {ar}.{aa}.{av} (sim {float(sims[alt]):.3f}) — \"{afrag}\""
            )
    body = "\n".join(lines) + "\n\n"
    tail = text[m.end():]
    cuts = []
    h = re.search(r"(?m)^#{1,6}\s+\S", tail)
    if h:
        cuts.append(h.start())
    f = re.search(r"(?m)^---\s*$", tail)
    if f:
        cuts.append(f.start())
    end = m.end() + (min(cuts) if cuts else len(tail))
    Path(path).write_text(text[: m.start()] + body + text[end:])
    print(f"rewrote {len(lines) - 2} echoes in {path}")
    return 0


SIMLINE_RE = re.compile(r'(?m)^- (\d+)\.(\d+)\.(\d+) \(sim (0\.\d+)\) — "([^"]+)"')


def key_index(rows):
    return {(r[0], r[1], r[2]): i for i, r in enumerate(rows)}


def refresh_sims(target, rows, V):
    """Update (sim 0.xxx) numbers in scaffold lines only — labels and
    hand-written analytical lines are left untouched."""
    paths = (
        sorted((Path(parva_io.PARVAS) / "Adi_Parva" / "stories").glob("*.md"))
        if target == "all"
        else [Path(target)]
    )
    kidx = key_index(rows)
    touched = 0
    for path in paths:
        text = path.read_text()
        matches = list(SIMLINE_RE.finditer(text))
        if not matches:
            continue
        quotes = [m.group(5) for m in matches]
        vecs = embed(quotes)
        out = []
        last = 0
        changed = 0
        for m, qv in zip(matches, vecs):
            key = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
            i = kidx.get(key)
            if i is None:
                out.append(text[last:m.end()])
                last = m.end()
                continue
            qn = qv / max(float(np.linalg.norm(qv)), 1e-9)
            new = float(np.dot(V[i], qn))
            if abs(new - float(m.group(4))) > 0.001:
                changed += 1
            repl = f'- {key[0]}.{key[1]}.{key[2]} (sim {new:.3f}) — "{m.group(5)}"'
            out.append(text[last:m.start()] + repl)
            last = m.end()
        out.append(text[last:])
        if changed:
            path.write_text("".join(out))
            touched += 1
            print(f"{path.name}: {changed}/{len(matches)} sims updated")
        else:
            print(f"{path.name}: {len(matches)} sims already current")
    print(f"done — {touched} files updated")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify", metavar="TARGET", help="render file or 'all'")
    ap.add_argument("--rewrite", metavar="FILE", help="one file, regenerates section")
    ap.add_argument("--refresh-sims", metavar="TARGET", help="update (sim N) numbers only; FILE or 'all'")
    ap.add_argument("--min-sim", type=float, default=0.35, metavar="S")
    ap.add_argument("--max-probes", type=int, default=12, metavar="N")
    ap.add_argument("--topn", type=int, default=5, metavar="N",
                    help="alternates printed beside each rewritten echo")
    args = ap.parse_args()
    if not (args.verify or args.rewrite or args.refresh_sims):
        ap.error("one of --verify/--rewrite/--refresh-sims is required")

    rows, V = load_store()
    print(f"store: {len(rows)} embedded verses")

    if args.refresh_sims:
        return refresh_sims(args.refresh_sims, rows, V)
    if args.rewrite:
        return rewrite_file(args.rewrite, rows, V, args.min_sim, args.max_probes, args.topn)

    if args.verify == "all":
        stories = Path(parva_io.PARVAS) / "Adi_Parva" / "stories"
        files = sorted(stories.glob("*.md"))
        for f in files:
            rep = verify_file(f, rows, V)
            if rep:
                print(rep)
        return 0
    rep = verify_file(Path(args.verify), rows, V)
    print(rep or "no resonance section")
    return 0


if __name__ == "__main__":
    sys.exit(main())
