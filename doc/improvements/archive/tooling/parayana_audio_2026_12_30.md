---
title: "Parayana audio for our parvas — mirror itihasa Vāgdhenu m4a, one parva at a time"
status: executed
filed: "2026-12-30"
area: "helpers/parayana_audio.py, helpers/parayana_query.py, helpers/fresh.py, Parvas/*_Parva/parayana/ (gitignored), Makefile"
slices:
  - id: S1
    title: "Adi Parva (1): mirror 10,961 m4a files + manifest"
    status: "done"
  - id: S2
    title: "Sabha Parva (2): 4,383 m4a files"
    status: "done"
  - id: S3
    title: "Vana Parva (3): 12,211 m4a files"
    status: "done"
  - id: S4
    title: "Virata Parva (4): 3,482 m4a files"
    status: "done"
  - id: S5
    title: "Udyoga Parva (5): 6,713 m4a files"
    status: "done"
  - id: S6
    title: "Playback/query helper + fresh check leg"
    status: "done"
---

# Pārāyaṇa audio for our parvas — Vāgdhenu m4a via itihasa

**Date:** 2026-12-30 · **Status:** executed 2026-12-31 (S1–S6 done) ·
**Decision:** mirror the already-rendered itihasa.io per-verse m4a files
one parva at a time into a gitignored `parayana/` subdir of each parva;
do **not** transcode to mp3 and do **not** attempt local GPU/OpenCL TTS.

## Findings

### 1. itihasa.io audio is already Vāgdhenu-rendered for our exact parvas

The itihasa.io `/mahabharata/parayana` player uses Vāgdhenu (Prof.
Prathosh A.P., IISc Bengaluru) and serves one m4a per verse.

- Manifest: `https://itihasa.io/api/audio-manifest?work=mahabharata`
  reports `format: m4a`, 2,310 available sargas/adhyāyas, **96,363**
  audio files, `updated_at: 1797707266`; `available_sargas` covers all
  18 parvas.
- URL template (from the parayana page JS):
  `https://pub-923e62a110d84cf1a4d833aad477ee59.r2.dev/mb/<parva>/<adhyaya>/<verse>.m4a?v=<updated_at>`
  (default page format `m4a`; mahabharata query `?v=2` fallback).
- Our source base is the same Kumbhakonam edition; manifest adhyāya
  counts for our five ingested parvas match ours exactly:
  **260 / 103 / 315 / 78 / 196**.
- Live checks: `5.1.1.m4a?v=2` → HTTP 200, 82,315 B, 12.33 s;
  `5.196.38.m4a?v=2` → HTTP 200, 91,193 B.
- Audio format: AAC, 24 kHz mono, ~49–53 kbps.

### 2. 1.1.1–20 trial (2026-12-30)

Downloaded Adi 1.1.1–20 from the R2 bucket into
`/mnt/data/tmp/opencode/parayana_trial/`:

| Output | 20 verses | Notes |
|---|---:|---|
| m4a source | **1.29 MB**, 207.96 s | ~64.6 KB/verse avg (50–98 KB) |
| mp3 `libmp3lame -b:a 64k` | 1.68 MB | ~30% larger, lossy→lossy |

Extrapolated to all 37,750 rows: **~2.44 GB m4a** (~708 / 283 / 789 /
225 / 434 MB for parvas 1–5 respectively) vs ~3.2 GB mp3. ffmpeg 8.0.1
and mencoder are installed, but transcoding only increases size and
adds generation loss; keep m4a.

### 3. Local synthesis is not viable on this host

- Hardware: Intel i5-6500 (4 cores), 14 GiB RAM, no CUDA GPU;
  **Intel HD Graphics 530** exposes `OpenCL 3.0 NEO` (clinfo).
- **Vāgdhenu** requires Python 3.10 + CUDA 12.1 or Apple-silicon MLX.
  Its `src/render.py` / `render_core.py` hardcode CUDA; there is no
  OpenCL or supported CPU/OpenVINO path. Weights are ~3.2 GB
  (`voice_steer` 1.35 GB, `voice_armA` 1.35 GB, `voc_bigvgan` 450 MB,
  `vocab.txt` 11 KB); `render.py` emits dry 24 kHz hemistich wavs and
  leaves tanpura/assembly to an external postaudio step.
- **OmniVoice** (`k2-fsa/OmniVoice`): Qwen3-0.6B diffusion-LM TTS,
  600+ languages incl. `sa`, ~3.25 GB weights, RTF ~0.025 on GPU, voice
  cloning/design. Code Apache-2.0 but **weights CC-BY-NC** (non-commercial);
  general speech, not meter-aware chant; demo Space is ZeroGPU only.
- **Svara-TTS** (`kenpath/svara-tts-v1`): 3B Orpheus-style + SNAC
  24 kHz, ~13.2 GB, 19 languages incl. Sanskrit, Apache-2.0, style tags;
  expressive Indic speech, not metered pārāyaṇa; Space is ZeroGPU and a
  local CPU fp32 fallback (13 GB model) does not fit this host.
- PyTorch has no OpenCL backend for Gen9 iGPU; none of the TTS stacks
  can use HD 530 OpenCL. Local rendering would require a rented CUDA
  GPU (or Apple silicon) and is deferred.

### 4. Corpus stats relevant if we ever self-render

`shlokas.duckdb`: 37,750 rows (p1 10,961; p2 4,383; p3 12,211;
p4 3,482; p5 6,713), 37,743 with Sanskrit, 7 Udyoga rows NULL. No meter
column; OCR text includes `॥ N ॥` markers / hyphen breaks. Cheap
marker-strip + Vāgdhenu pure-text `detect_meter_key` over 37,743 rows:
`anushtubh` 28,802 (76.3%), unknown 8,253 (21.9%, mostly OCR typos /
prose / partial), `upajati` 473, `vamshastha` 100, `indravajra` 72,
`upendravajra` 40, etc.; 2 padas for 34,564 rows (91.6%). Any future
self-render needs a text-clean layer and meter QA first.

## Adopted design

Store under each parva's gitignored subdir:

```text
Parvas/<Name>_Parva/parayana/          # gitignored
  audio/<adhyaya>/<verse>.m4a         # per-verse m4a from itihasa R2
  manifest.json                        # per-verse coverage + hashes
  adhyaya/<adhyaya>.m4a                # optional lossless concat per adhyaya
  adhyaya_manifest.json                # per-adhyaya durations/sha256/ranges
```

`manifest.json` records provenance and verification per verse:
`parva`, `adhyaya`, `verse`, relative `path`, `bytes`, `sha256`,
`source_url`, plus top-level `source_engine` =
`Vāgdhenu (Prof. Prathosh A.P., IISc Bengaluru) via itihasa.io R2`,
`source_manifest`, `updated_at`, `format: m4a`, `fetched_at`,
`missing` list and `complete` flag.

Helper: `helpers/parayana_audio.py` (stdlib + DuckDB; logs to
`logs/parayana_audio_parva<N>.log`):

- `--check --parva N` — compare `shlokas.duckdb` keys vs local audio;
  exit 1 if missing; optionally restrict `--adhyaya A`.
- `--apply --parva N` — download missing files with retries/concurrency
  (worker default 8), atomic writes, skip existing non-empty m4a,
  write/refresh manifest; resumable.
- Audio files follow the local parva-relative layout above; source URLs
  are built from the R2 template with the manifest `updated_at`.

Make targets:

```bash
make parayana-check PARVA=1
make parayana-apply PARVA=1
make parayana-combine PARVA=1 [ADHYAYA=A] [FORCE=1]
```

No mp3 step. Audio/manifests are derived and gitignored
(`Parvas/*_Parva/parayana/`); helper, Makefile, and this proposal are
tracked.

### Per-adhyaya combined audio (lossless concat)

`--combine` builds one m4a per adhyaya with ffmpeg's concat demuxer and
stream copy: `-f concat -safe 0 -c copy -movflags +faststart` (AAC
pass-through, **no re-encode**; ffmpeg is cleaner/faster here than
mencoder, which would transcode). Per-verse files are retained for
range/verse playback. Source ordering/verse set comes from
`shlokas.duckdb`; missing verse files skip that adhyaya and fail the run.
Combined output lives under the same gitignored `parayana/adhyaya/`.

Adi Parva combined run (2026-12-30, `--workers 4`):

- **260/260 adhyayas**, 0 failed, **23.7 s**, **661 MB**
- total duration **112,676.8 s (~31.3 h)**
- adhyaya 1: 304 verses, 20,905,687 B, 3,445.46 s (~57.4 min)
- adhyaya 2: 396 verses, 24,002,514 B, 3,925.95 s (~65.4 min)
- last adhyaya 260: 21 verses, 1,272,870 B, 206.63 s
- `adhyaya_manifest.json`: `complete: true`, all 260 entries with
  verse_start/verse_end/verse_count/path/bytes/duration/sha256.

Adi storage now: 694 MB per-verse + 661 MB combined (~1.35 GB) under
the ignored `Parvas/Adi_Parva/parayana/`.

Sabha Parva (S2): download with `--workers 2` completed 4,383/4,383
in 1,056.6 s (0 failed); combine completed **103/103 adhyayas**, 0
failed, in 13.6 s; total Sabha `parayana/` size 541 MB (per-verse +
combined), manifests complete with no missing entries.

Vana Parva (S3): download with `--workers 2` completed 12,211/12,211
in 2,781.1 s (46m21s, 0 failed, 4.4 files/s); combine completed
**315/315 adhyayas**, 0 failed, in 53.5 s; total Vana `parayana/`
size 1.5 GB (per-verse + combined), manifests complete with no missing
entries.

Virata Parva (S4): download with `--workers 2` completed 3,482/3,482
in 819.4 s (13m39s, 0 failed, 4.3 files/s); combine completed
**78/78 adhyayas**, 0 failed, in 12.3 s; total Virata `parayana/`
size 449 MB (per-verse + combined), manifests complete with no missing
entries.

Udyoga Parva (S5): download with `--workers 2` completed 6,713/6,713
in 1,520.0 s (25m20s, 0 failed, 4.4 files/s); combine completed
**196/196 adhyayas**, 0 failed, in 21.6 s; total Udyoga `parayana/`
size **856 MB** (per-verse + combined); manifests complete with no
missing entries. All five ingested parvas (S1–S5) now mirrored and
combined.

If larger multi-adhyaya files are wanted later, the same list builder
can take an adhyaya range; current layout is one file per adhyaya.

## Slices

| Slice | Parva | Verses | Est. m4a | Status |
|---|---|---:|---:|---|
| S1 | Adi (1) | 10,961 | ~708 MB | done (10,961/10,961) |
| S2 | Sabha (2) | 4,383 | ~283 MB | done (4,383/4,383; combined 103/103) |
| S3 | Vana (3) | 12,211 | ~789 MB | done (12,211/12,211; combined 315/315; 1.5 GB) |
| S4 | Virata (4) | 3,482 | ~225 MB | done (3,482/3,482; combined 78/78; 449 MB) |
| S5 | Udyoga (5) | 6,713 | ~434 MB | done (6,713/6,713; combined 196/196; 856 MB) |
| S6 | playback/query + fresh check leg | — | — | done |

Each slice completes when `parayana-check --parva N` reports
`present == expected` and `manifest.complete == true`, with a spot-check
`ffprobe` showing AAC 24 kHz mono.

## S6 — playback/query + fresh check (done 2026-12-31)

- **`helpers/parayana_query.py`**: resolves per-verse m4a, combined
  per-adhyaya m4a, or a parva summary from the ignored manifests.
  Supports `--json` and `--play` (ffplay/mpv); Make target
  `make parayana-query PARVA=N [ADHYAYA=A VERSE=V]`. Smoke-tested on
  Udyoga `5.33.1`, `5.33`, and Adi parva summary.
- **`helpers/fresh.py`**: added `parayana` as the eighth freshness leg.
  It validates per-verse and per-adhyaya manifests plus file sizes
  against `shlokas.duckdb` row/adhyaya counts; apply runs
  `parayana_audio.py --apply --workers 2` + `--combine --workers 3` for
  stale parvas. Live log: `logs/fresh_parayana.log`.
  Verified `fresh.py --check --legs parayana` = fresh in 1.0 s
  (`p1=10961v/260a p2=4383v/103a p3=12211v/315a p4=3482v/78a
  p5=6713v/196a`).

## Risks / notes

- External dependency on itihasa's public R2 bucket (`itihasa.io` /
  Vāgdhenu attribution required; verify redistribution terms before
  publishing mirrored audio). Mirroring locally is for study/use and is
  gitignored.
- Query param `?v=<updated_at>` is cache-busting only; R2 serves the
  object regardless; record exact source URL in manifest.
- 404/missing verses: helper records failures and exits non-zero; none
  expected for the five ingested parvas because numbering/edition match.
- Future self-render with Vāgdhenu (or OmniVoice/Svara for adjacent
  narration) can reuse the same manifest/layout; only m4a is canonical
  now.
