# Archived proposals

Executed or closed proposals moved out of `../proposals/`, grouped by
area (`<area>/<name>.md`). Add one index line per archived proposal:
name, date executed, and a one-line outcome.

- `stories/render_lane_throughput_2026_12_22.md` — executed 2026-12-22;
  S1–S5 landed (`render_extract --outdir`, explicit Hy4-flash pin + max-2
  lane cap, front-loaded grammar limits, hardened bulk-judge prompts,
  `make render-closeout`); four 20-verse trials logged, mismatch 0 in all,
  SubQ shelved, Hy4-flash retained as operator's default render model.
- `stories/wbw_uniform_rewrite_2026_12_14.md` — executed 2026-12-15;
  S1/S2 as the v2 rewrite (328 files), S3 as the v3 rewrite (314 files /
  3,981 Word-by-word pairs). Post-rewrite grammar-tag coverage 96.4%,
  agree-of-parsed 99.2%.
- `tooling/validation_layer_2026_12_14.md` — executed 2026-12-15; S1–S4:
  OKF story header on all 665 files, `static_checks.py`, md-lint wrapper,
  `make story-qa`/`validate`; katha `sections` rows carry
  `upaparva`/`adhyaya`.
- `tooling/katha_sana_embed_twoserver_investigation_20261225.md` —
  closed 2026-12-30; two-server bge round-robin (:8734+:8736) gave no
  per-file gain (~9–11 s/file) and oversubscribed 4 cores — not adopted.
  Embed pipeline optimized demand-side instead (no-aliases, 1200-char
  queries, per-text parallel POSTs, shared cache);
  `helpers/resonance_pass.py` runs single-server. katha_fresh bulk
  balancing deferred to end-of-arc work.
- `tooling/parayana_audio_2026_12_30.md` — executed 2026-12-31;
  S1–S5 mirrored 37,750 per-verse Vāgdhenu m4a from itihasa R2 into
  gitignored `Parvas/<Name>_Parva/parayana/` and combined 952 adhyāyas
  losslessly (Adi 260, Sabha 103, Vana 315, Virata 78, Udyoga 196);
  S6 added `helpers/parayana_query.py`, `make parayana-query`, and the
  `parayana` fresh leg (all five parvas fresh).
