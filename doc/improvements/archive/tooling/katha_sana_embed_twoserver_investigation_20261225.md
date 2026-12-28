# Proposal: investigate two-server bge embedding for katha/sana legs

Date: 2026-12-25 · Status: **archived/closed 2026-12-30** — two-server round-robin showed no per-file gain and oversubscribed the 4 cores; the embed pipeline was optimized demand-side instead (no-aliases, 1200-char queries, per-text parallel POSTs, shared cache) and `helpers/resonance_pass.py` now runs single-server (`EMBED_URLS = [SQ.HTTP_URL]`). Outcome recorded in `doc/improvements/archive/README.md` and `doc/improvements/completed.md` §10.

## Problem

`katha_fresh` is now the long pole in the render closeout: a full pass takes **8–10 hours** (operator report, 2026-12-25). Volume of generated + re-judged + modified story files keeps growing, so every closeout cycle dirties more sections than the incremental `--update` path can absorb quickly. The sana shloka leg shares the same single embed server and the same structural limit. The question is whether running a second bge-m3 server and load-balancing embed POSTs across both measurably helps — or whether thread oversubscription on 4 cores makes throughput worse.

## Current state (2026-12-25)

Servers (4-core host):

| Port | Model | Flags | Role |
|---|---|---|---|
| :8733 | granite-embedding-97M Q8_0 | `-np 2 -t 3` | apparatus/build embeds |
| :8734 | bge-m3 Q8_0 | `-np 2 -t 3` | sana + katha embeds (single URL in `helpers/embed_server.py`) |
| :8735 | granite-embedding-97M Q8_0 | `-np 2 -t 3` | apparatus search |
| :8736 | bge-m3 Q8_0 | `-np 2 -t 2` | **added 2026-12-25 for resonance load balancing** |

Binary: `/home/arun/Research/findata-graph/models/llamacpp/bin/llama-server`, model `models/bge-m3-q8_0.gguf`, `-c 16384 -b 16384 -ub 16384 --embeddings --pooling mean`.

Baseline load observation that motivated this: after the resonance demand-side optimization (no alias variants, 1200-char queries, embed cache), load average with the single bge fell to ~1.6–1.9 on 4 cores — i.e. one server was no longer saturated, leaving headroom a second instance could use. Total threads with both servers at current flags = 5 on 4 cores.

## Changes already stored in `helpers/` (resonance pilot evidence)

Yes — the resonance load balancing is canonical in **`helpers/resonance_pass.py`** (not only in scratch):

- `EMBED_URLS = [SQ.HTTP_URL, 'http://127.0.0.1:8736/v1/embeddings']` (line ~79) with `_next_embed_url()` locked round-robin (lines ~84–90) and per-text POSTs via `ThreadPoolExecutor(max_workers=4)` in `_cached_embed` (lines ~98–112).
- Demand-side options also in the same file: `--qchar` (default 1200), `--no-verse-view`, `--no-aliases` (globals `QCHAR`/`NO_VERSE`/`ALIASES`).
- The scratch original `/mnt/data/tmp/opencode/resonances_vana/fast_pass.py` is **not** canonical; treat `helpers/resonance_pass.py` as the source of truth.
- Not yet done (the subject of this proposal): `helpers/embed_server.py` still exposes a single `BGE_URL` (:8734) used by `katha_fresh` and the sana fresh leg. No production embed path has been changed.

Resonance measurements so far (9 timing files, idle server): sequential in-process 179s → 2-way parallel 165s → no-aliases 82s. Two-server round-robin during the bulk run showed both servers accumulating CPU (:8736 CPU time climbing from ~0), but per-file pace stayed ~9–11s — the resonance embed calls are mostly single-text and query-sequential, so they under-use parallel slots. `katha_fresh`’s embed loop is a bulk queue and is the better candidate for balancing; that is what this investigation must prove or refute.

## Investigation questions

1. **Single-server baseline:** with only :8734 (`-t 3`) serving, what throughput (texts/s), POST latency (p50/p95), server %CPU and load average does a controlled katha embed delta achieve? Same for a sana shloka delta.
2. **Two-server effect:** with :8734 (`-t 3`, untouched) + :8736 (`-t 2`) round-robined in `embed_server.py`, does throughput improve, stay flat, or **crash** from oversubscription (5 threads / 4 cores, cache contention)? Decision criterion: adopt only if throughput gain ≥25% with load average ≤ cores and no p95 regression.
3. **Thread split variants:** (a) `-t 3 + -t 2` (5 total, current experimental posture); (b) `-t 2 + -t 2` (4 total, requires restarting :8734 — only with explicit operator approval since it perturbs the running server); (c) client parallelism 2 vs 4 vs 8 against (a)/(b).
4. **Cache interaction:** embed cache is keyed by (sha256(text), model) in `Parvas/database/embed_cache.duckdb`; vectors from both servers must be bit-identical (same model/quant — spot-check cosine == 1.0 on paired POSTs). Verify no slot-state leakage cross-queue (`-np 2` per server).

## Method

- Controlled subsets, idle machine (no resonance stream running): e.g. a 500-section katha delta (sections from a known set of modified story files, `ORDER BY rowid` per the Sabhā lesson) and a 1,000-shloka sana delta. Same texts, same cache-cold start per configuration.
- Configurations: (a) :8734 alone, clients 2/4; (b) :8734+:8736 round-robin, clients 4; (c) if (b) shows contention, `-t 2 + -t 2` variant.
- Metrics per run: texts/s end-to-end, per-POST latency p50/p95, server CPU-time delta (`ps` TIME), load average (1-min), embed-cache hit count.
- Guardrails: never run two `katha_fresh` writers concurrently (single-writer DuckDB lock); stop/avoid the resonance bulk stream during measurements; record machine load from unrelated processes.

## Risks / notes

- RAM: each bge instance ~1.5–2 GB resident — acceptable, but confirm during tests.
- findata precedent (2026-09-06): multi-input batched POSTs are ~4.5× slower in llama.cpp; keep per-text POSTs regardless of server count.
- `katha_fresh --update` also rebuilds `story_citations` (no embeds) — that portion is unaffected by server count and should be timed separately so embed gains aren’t masked.
- Apparatus (granite :8733/:8735) is out of scope: different model, already two instances.

## Sequencing

1. Resonance bulk (Vana remaining ~593 files) completes on the current :8734 + :8736 round-robin in `resonance_pass.py`.
2. Run this investigation on controlled deltas; record results in this file.
3. If criterion met: generalize round-robin into `helpers/embed_server.py` (`BGE_URLS` rotation) for `katha_fresh` + sana legs, re-time a full `--update`, update closeout docs.
4. If not met: keep single-server embeds; record the negative result here and consider demand-side cuts for katha instead (e.g. section-text truncation, already partly done via changed-section-only updates).

## Results — trials run 2026-12-25 (evening, operator-requested before Adi fix bulk)

Script: `/mnt/data/tmp/opencode/resonances_vana/embed_trial.py` (400 distinct story texts, ≤1200 chars, deterministic order, per-text POSTs, identical set per config). Machine noise floor during trials: load average 3.3–5.0 (Opera + OpenCode MainThread + 4 llama-servers resident); comparisons are same-machine/same-noise relative, not absolute laboratory numbers.

Vector identity (20 texts POSTed to both servers): **cosine min 0.9999999999999998, mean 1.0** — vectors bit-identical across :8734/:8736, so round-robin cache sharing is safe. ✔

| Config | texts/s | p50 | p95 | server CPU-s (400 texts) |
|---|---|---|---|---|
| :8734 alone, clients=1 (current `katha_fresh` pattern) | 1.26 | 0.64s | 1.70s | 865 |
| :8734 alone, clients=2 | **1.54** | 1.24s | 2.29s | 764 |
| :8734 alone, clients=4 | 1.47 | 2.57s | 4.16s | 786 |
| :8734+:8736 RR, clients=2 | 1.30 | 1.37s | 3.10s | 1036 (575+461) |
| :8734+:8736 RR, clients=4 | 1.35 | 2.55s | 6.36s | 1008 (565+443) |

**Verdict: criterion NOT met — do not adopt two-server embeds for katha/sana bulk.** Two-server is neutral-to-negative (−16% vs best single at clients=2; −8% at clients=4), worsens p95, and burns ~35% more total CPU. Root cause confirmed: a single server at `-t 3 -np 2` already saturates ~2.7 cores with one client; adding a `-t 2` instance makes 5 bge threads + 2 granite servers on 4 cores (load 4–5 during trials) — oversubscription, exactly the failure mode this investigation was asked to check. The earlier resonance-bulk observation (“load fell to ~1.7 with one server”) does **not** generalize: that workload is cache-heavy and query-sequential (~0.6 embeds/s needed), far below the ~1.3–1.5 texts/s server ceiling; under bulk load the single server is the bottleneck regardless of client count.

**Adopted instead (for katha_fresh, when its completion is scheduled):**
1. Parallel embed loop with **clients=2 against :8734 only** (+22% over sequential, best p95/throughput balance; clients=4 gains nothing — slot queueing at `-np 2`).
2. Bigger lever is demand-side: trial texts were truncated to 1200 chars. Full-section embeds at client=1 extrapolate to the observed 8–10h full pass (~0.4 texts/s at full length). Truncating embed texts (as resonance queries already do) would cut this several-fold but changes index semantics — operator decision, not yet taken.
3. `helpers/resonance_pass.py` round-robin across :8734/:8736 is **harmless at resonance load** (cache + low concurrency; Vana bulk ran 10.7s/file) and vectors are identical, so it may stay; it must not be cited as a throughput optimization. `:8734` flags (`-t 3 -np 2`) remain untouched; `-t 2 + -t 2` variant not tested (requires restarting :8734) and now moot given the negative result.

## Decision (2026-12-25, operator approved)

- **Embed config:** single `:8734` (`-t 3`, untouched) with **2 clients** — measured best in load trials (1.54 texts/s; two-server RR rejected, criterion missed).
- **Truncation (base case = option 1):** new section embeds truncated to 1200 chars; **older full-text vectors untouched** — dual-rank (RRF) fusion between truncated-new and full-old legs instead of mixed raw cosine. Approximate evidence: ~3–4x embed speedup (0.4/s full → 1.54/s at 1200ch); demand-test proxies show 72–84% top-hit preservation at 1200ch; findata convo precedent (8 KiB snippet embed + full-text FTS, `rebuild_convo_search.py` SNIPPET_CAP = 8*1024).
- **`:8736` shutdown** when resonance completes (avoid idle ~490 MB RSS); remove `:8736` from `EMBED_URLS` in `helpers/resonance_pass.py` simultaneously.
- **Implementation deferred** until resonance work is over; applies to `katha_fresh` completion (remaining 2,024 sections) when resumed.
