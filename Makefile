PY = .venv/bin/python3
H = helpers
# PARVA is optional everywhere it appears: 0 = whole unified store (default
# for query/exact); eval defaults to Sabha (2, the RRF trial set).
PARVA ?= 0

.PHONY: help llamacpp-start llamacpp-health llamacpp-stop llamacpp-restart \
        bge-server bge-status bge-stop granite-server granite-status granite-stop query exact eval \
        sana-check sana-apply katha-check katha-fresh katha-query embed-gc \
        doc-fresh doc-query master-query search-fresh \
        parayana-check parayana-apply parayana-combine parayana-query \
        ingest-check preflight story-check story-qa story-citation-check \
        render-closeout \
        okf-concepts ontology-check \
        judge-check store-qa validate \
        maint maint-check snapshot db-backup

help:
	@echo "sanathanam tooling (unified store Parvas/database/shlokas.duckdb + katha + doc + git legs):"
	@echo ""
	@echo "  make llamacpp-start  Start BOTH embed legs (bge :8734 + granite :8735)"
	@echo "  make llamacpp-health Health probe both legs: process + port + dims (exit 1 = unhealthy)"
	@echo "  make llamacpp-stop   Stop both legs (exact PID TERM, 15s port-free wait)"
	@echo "  make llamacpp-restart  Stop then start both legs"
	@echo "  make bge-server      Start bge-m3 Q8_0 llama-server leg (:8734, 1024-d)"
	@echo "  make bge-status      Health probe: process + port + embedding dims"
	@echo "  make bge-stop        Stop the leg (exact PID TERM)"
	@echo "  make granite-server  Start granite-embedding-97m-r2 leg (:8735, 384-d) — embed_alt A/B leg"
	@echo "  make granite-status  Health probe for the granite leg"
	@echo "  make granite-stop    Stop the granite leg"
	@echo "                       (both legs via helpers/llama_servers.sh; bare args = all legs)"
	@echo '  make query Q="..."   Semantic verse search (PARVA=0 all parvas, PARVA=N to scope)'
	@echo '  make exact K=2.70.16 Typed-key verse lookup (PARVA=0 all, else per-parva)'
	@echo "  make eval            Golden-set eval, MRR@10 (PARVA=2 Sabha default, RRF serving shape)"
	@echo "  make sana-check      sana leg drift report (sanskrit/vector gaps)"
	@echo "  make sana-apply      sana leg fill (embed missing rows via :8734)"
	@echo "  make katha-check     katha story-index drift report"
	@echo "  make katha-fresh     katha story-index refresh, incremental by default (APPLY=1 = full rebuild)"
	@echo '  make katha-query Q="..."  Search story renders; scope with PARVA=N UPAPARVA=name ADHYAYA=N FILE=path-fragment'
	@echo "  make preflight       Render-side store gate (cheap census vs baseline; PARVA=N)"
	@echo "  make doc-fresh       doc leg index rebuild"
	@echo '  make doc-query Q="..."    Search docs'
	@echo '  make master-query Q="..." Federated search: sana+katha+doc+git legs'
	@echo "  make search-fresh           Composite gate, all legs (exit 1 if stale)"
	@echo "  make search-fresh APPLY=1   Rebuild every stale leg"
	@echo "  make search-fresh LEGS=katha[,sana]   Restrict check/apply to named legs"
	@echo "  make parayana-check PARVA=N Pārāyaṇa m4a coverage check (one parva)"
	@echo "  make parayana-apply PARVA=N Mirror missing pārāyaṇa m4a for PARVA"
	@echo "  make parayana-combine PARVA=N Combine per-verse m4a into per-adhyaya m4a (ffmpeg copy)"
	@echo "  make parayana-query PARVA=N [ADHYAYA=A VERSE=V] Resolve local pārāyaṇa audio (JSON=1, PLAY=1)"
	@echo "  make story-citation-check   Read-only citation/prose consistency check (errors block)"
	@echo "  make judge-check            sha256 freshness of bulk-judge verdict ledgers"
	@echo "  make store-qa               Store invariant checks (ingest + gloss review)"
	@echo "  make ingest-check           Post-ingest census gate (NULLs, fragments, dup chunks) vs baseline"
	@echo "  make story-check            Story-render structural gate: locked template blocks (PARVA=N renders)"
	@echo "  make render-closeout        Host-side closeout after lanes: story-check --grammar --no-cache + resync + nav + judge ledger (PARVA=N)"
	@echo "  make okf-concepts           Check generated OKF concept notes (APPLY=1 emits/prunes)"
	@echo "  make ontology-check         UPAPARVA_REGISTRY / ontology.md / concept-note parity (scope-free)"
	@echo "  make story-qa               Fast validation layer: static checks + keys doc + md-lint (FULL=1 corpus)"
	@echo "  make validate               Pre-commit gate: story-check --changed + katha-check + story-qa"
	@echo "  make maint                  db_maint (vacuum/analyze + dead-block census) + snapshot"
	@echo "  make maint-check            Read-only health: dead-block census + ingest gate + katha drift"
	@echo "  make embed-gc               Evict dead embed-cache rows (report-only; APPLY=1 deletes)"
	@echo "  make snapshot               zstd recovery points into db-backups/ (gitignored)"

# unified toggles: no leg arg = all legs (llama_servers.sh LEGS table is
# the source of truth for ports/models/dims — flags live there, not here)
llamacpp-start:
	$(H)/llama_servers.sh start

llamacpp-health:
	$(H)/llama_servers.sh status

llamacpp-stop:
	$(H)/llama_servers.sh stop

llamacpp-restart:
	$(H)/llama_servers.sh restart

bge-server:
	$(H)/llama_servers.sh start bge

bge-status:
	$(H)/llama_servers.sh status bge

bge-stop:
	$(H)/llama_servers.sh stop bge

granite-server:
	$(H)/llama_servers.sh start granite

granite-status:
	$(H)/llama_servers.sh status granite

granite-stop:
	$(H)/llama_servers.sh stop granite

query:
	$(PY) $(H)/sana_query.py --parva $(PARVA) "$(Q)"

exact:
	$(PY) $(H)/sana_query.py --parva $(PARVA) --exact $(K)

eval:
	$(PY) $(H)/eval_golden.py --parva $(PARVA) --rrf

sana-check:
	$(PY) $(H)/sana_fresh.py --check

sana-apply:
	mkdir -p logs && bash -o pipefail -c '$(PY) $(H)/sana_fresh.py --apply 2>&1 | tee logs/fresh_sana.log'

# default = incremental update (cheap, scale-safe); full rebuild on APPLY=1
katha-fresh: preflight story-check
	mkdir -p logs && bash -o pipefail -c '$(PY) $(H)/katha_fresh.py $(if $(APPLY),--apply,--update) 2>&1 | tee logs/fresh_katha.log'

katha-check:
	$(PY) $(H)/katha_fresh.py --check

# header/path scope rides through when set (PARVA=0 = all, as elsewhere)
katha-query:
	$(PY) $(H)/katha_query.py "$(Q)" \
		$(if $(filter-out 0,$(PARVA)),--parva $(PARVA),) \
		$(if $(UPAPARVA),--upaparva $(UPAPARVA),) \
		$(if $(ADHYAYA),--adhyaya $(ADHYAYA),) \
		$(if $(FILE),--file "$(FILE)",)

doc-fresh:
	$(PY) $(H)/fresh.py --apply --legs doc

doc-query:
	$(PY) $(H)/doc_query.py "$(Q)"

master-query:
	$(PY) $(H)/master_query.py "$(Q)"

search-fresh:
	$(PY) $(H)/fresh.py --check $(if $(APPLY),--apply) $(if $(LEGS),--legs $(LEGS))

parayana-check:
	$(PY) $(H)/parayana_audio.py --check --parva $(PARVA) $(if $(ADHYAYA),--adhyaya $(ADHYAYA),)

parayana-apply:
	$(PY) $(H)/parayana_audio.py --apply --parva $(PARVA) $(if $(ADHYAYA),--adhyaya $(ADHYAYA),)

parayana-combine:
	$(PY) $(H)/parayana_audio.py --combine --parva $(PARVA) $(if $(ADHYAYA),--adhyaya $(ADHYAYA),) $(if $(FORCE),--force,)

parayana-query:
	$(PY) $(H)/parayana_query.py --parva $(PARVA) $(if $(ADHYAYA),--adhyaya $(ADHYAYA),) $(if $(VERSE),--verse $(VERSE),) $(if $(SUMMARY),--summary,) $(if $(JSON),--json,) $(if $(PLAY),--play,)

ingest-check:
	$(PY) $(H)/ingest_check.py --check --gloss-review

story-check:
	$(PY) $(H)/story_check.py --parva $(if $(filter 0,$(PARVA)),1,$(PARVA)) $(if $(RANGE),--range $(RANGE),) $(if $(CHANGED),--changed,)

# validation layer (proposal validation_layer_2026_12_14): S1 schema/keys,
# S2 static checks, S3 md-lint. FULL=1 runs the whole corpus instead of the
# git dirty scope for static checks / uncached raw md-lint.
okf-concepts:
	$(PY) $(H)/validators/okf_concepts.py $(if $(APPLY),--apply,--check)
	$(PY) $(H)/validators/okf_concepts.py --check-doc

ontology-check:
	$(PY) $(H)/validators/static_checks.py --ontology-only

story-qa:
	$(PY) $(H)/validators/static_checks.py $(if $(FULL),--full,)
	$(PY) $(H)/validators/frontmatter_schema.py --check-doc
	$(PY) $(H)/validators/okf_concepts.py --check-doc
	$(PY) $(H)/misc/markdown_lint.py $(if $(FULL),--full,)

# read-only; exits 1 on errors, 0 with warnings. CITATION_JSON=path writes a report.
story-citation-check:
	$(PY) $(H)/story_citation_check.py --parva 1 --parva 2 \
		$(if $(CITATION_JSON),--json $(CITATION_JSON),) \
		$(if $(CITATION_WARN_ONLY),--warn-only,)

# hashes every ledger entry against the file on disk (latest entry wins).
judge-check:
	$(PY) $(H)/judge_ledger.py --check $(if $(JUDGE_WARN_ONLY),--warn-only,)

# pre-store-quality-slice store gate; expanded by shloka_store_quality S5.
store-qa:
	$(PY) $(H)/ingest_check.py --check --gloss-review
	$(PY) $(H)/store_check.py

validate:
	$(MAKE) story-check CHANGED=1
	$(MAKE) katha-check
	$(MAKE) apparatus-check
	$(MAKE) story-qa
	$(MAKE) ontology-check
	$(MAKE) story-citation-check
	$(MAKE) judge-check

# host-side closeout for a rendered arc (proposal
# render_lane_throughput_2026_12_22 S5): every gate once, on the host, after
# the lanes finish. PARVA is required (e.g. make render-closeout PARVA=3).
render-closeout:
	@test "$(PARVA)" != "0" || (echo "render-closeout needs PARVA=N" && exit 1)
	$(PY) $(H)/story_check.py --parva $(PARVA) --grammar --no-cache
	$(PY) $(H)/render_resync.py --parva $(PARVA) --apply
	$(PY) $(H)/render_resync.py --parva $(PARVA)
	$(PY) $(H)/story_nav.py --apply --force --parva $(PARVA)
	$(PY) $(H)/story_nav.py --check
	$(PY) $(H)/judge_ledger.py --check
	$(MAKE) ontology-check

# render-side gate: cheap store census (the GATED four), no OCR scan
preflight:
	$(PY) $(H)/render_extract.py --parva $(PARVA) --preflight-only

apparatus-check:
	$(PY) $(H)/apparatus_fresh.py --parva 1
	$(PY) $(H)/apparatus_fresh.py --parva 2
	$(PY) $(H)/apparatus_fresh.py --parva 3
	$(PY) $(H)/validators/apparatus_schema.py --check-doc
	$(PY) $(H)/validators/apparatus_schema.py --validate-store

db-backup:
	$(PY) $(H)/backup_stores.py --keep 3 --verify

snapshot:
	$(PY) $(H)/backup_stores.py --out db-backups --keep 3 --verify

maint-check: katha-check store-qa judge-check apparatus-check
	$(PY) $(H)/db_maint.py --check

embed-gc:
	$(PY) $(H)/gc_embed_cache.py $(if $(APPLY),--apply,)

maint:
	$(PY) $(H)/db_maint.py
	$(MAKE) snapshot
