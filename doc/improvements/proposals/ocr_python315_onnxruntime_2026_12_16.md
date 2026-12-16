---
title: "OCR on CPython 3.15 — unblock indra-ocr (onnxruntime cp315 wheels)"
status: proposed
filed: "2026-12-16"
area: "helpers/pdf/indra_engine.py, helpers/ocr_all_even.py, .venv"
slices:
  - id: S1
    title: "Install indra-ocr into the main 3.15 venv, smoke-test, retire venv-ocr314"
    status: "blocked upstream"
---

# OCR on CPython 3.15 — unblock indra-ocr (onnxruntime cp315 wheels)

**Date:** 2026-12-16 · **Status:** BLOCKED (upstream) ·
**Priority:** low until the unblock condition fires ·

## Problem

The main project venv is CPython **3.15**. `indra-ocr` — the Devanāgarī
OCR engine behind `helpers/pdf/indra_engine.py` and
`helpers/ocr_all_even.py` — depends on **onnxruntime**, and onnxruntime
publishes **no cp315 wheels**: latest stable 1.32.0 (2026-11-13) tops
out at cp311–cp314/cp314t (verified 2026-12-16 against PyPI, GitHub
releases, and wheelgap). So OCR cannot live in the main venv; the `onnx`
model-format package itself installs fine (cp312-abi3 wheels) —
onnxruntime is the sole blocker.

## Current state (interim, 2026-12-16)

OCR runs from a throwaway side venv:
`/mnt/data/tmp/opencode/venv-ocr314` (created with
`uv venv --python 3.14` + `uv pip install indra-ocr pymupdf`). Proven on
the Sabha arc: 13 chunk re-OCRs at 400 DPI finished in under a minute.
The venv is disposable — if `/mnt/data/tmp` is wiped, recreate it with
the same two commands.

Note: pymupdf is NOT the OCR engine — it rasterizes/splits PDF pages
(and extracts the text layer elsewhere); indra-ocr on onnxruntime does
the actual Devanāgarī recognition.

## Upstream tracking

- Issue: microsoft/onnxruntime#33271 "[Feature Request] Python 3.15
  wheels (cp315)" — open since 2026-10-11; heavy downstream traffic
  (uv/uvx, pymupdf, Ultralytics, pipecat-ai all parked on 3.14).
- PR: microsoft/onnxruntime#33359 "Add Python 3.15 to Python packaging"
  — open, unmerged; per maintainer comment it waits on **CPython 3.15
  being added to the manylinux build images**. No upstream timeline.

## Unblock condition (revisit trigger)

An onnxruntime release (1.33+ or a 1.32.x patch) whose PyPI wheel set
includes cp315 — equivalently, PR #33359 merged after the manylinux
image lands. Check with:
`curl -s https://pypi.org/pypi/onnxruntime/json | grep -o 'cp315[^"]*'`.

## S1 — when unblocked

1. `uv pip install indra-ocr` into the main `.venv`.
2. Smoke: re-OCR one Sabha chunk through
   `helpers/ocr_all_even.py` and diff against the venv-ocr314 output.
3. Delete `/mnt/data/tmp/opencode/venv-ocr314`.
4. Update the OCR note in `doc/improvements/pending.md` (Sabha bullet)
   and move this proposal to `doc/improvements/archive/tooling/`.
