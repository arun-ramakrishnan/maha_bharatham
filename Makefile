PY = .venv/bin/python3
H = helpers
PARVA ?= 1
# Pipeline scripts are shared: they live in the Adi parva directory and take
# --parva N to route to any parva's data dir (parva_info()). This resolves to
# the script dir, not the DATA dir (which may lack copies of the scripts).
SCRIPTS_DIR = $(shell $(PY) -c 'import sys; sys.path.insert(0,"helpers"); from parva_io import parva_info; print(parva_info(1)[1])')

.PHONY: help bge-server bge-status bge-stop query exact fresh-check fresh-apply \
        normalize attach embed eval

help:
	@echo "sanathanam tooling (uses .venv, local to this repo):"
	@echo "  PARVA=N (default 1) selects the parva for query/exact/fresh/normalize/attach/embed/eval"
	@echo ""
	@echo "  make bge-server    Start bge-m3 Q8_0 llama-server leg (:8734)"
	@echo "  make bge-status     Health probe: process + port + embedding dims"
	@echo "  make bge-stop       Stop the leg (exact PID TERM)"
	@echo "  make query Q=\"...\"  Semantic top-k verse retrieval (default top-8, PARVA-aware)"
	@echo "  make exact K=1.174.4  Typed-key exact verse lookup (PARVA-aware)"
	@echo "  make normalize       Build verse rows from pdf_pipeline md into parva DB"
	@echo "  make attach          Attach sanskrit from OCR slices (PARVA-aware)"
	@echo "  make embed           Embed missing rows via served Q8_0 (PARVA-aware)"
	@echo "  make eval            Golden retrieval eval, MRR@10 (PARVA-aware)"
	@echo "  make fresh-check     Drift report (verses / sanskrit / embedding, PARVA-aware)"
	@echo "  make fresh-apply     Attach sanskrit + embed missing rows (PARVA-aware)"

bge-server:
	$(H)/llama_bge_servers.sh start

bge-status:
	$(H)/llama_bge_servers.sh status

bge-stop:
	$(H)/llama_bge_servers.sh stop

query:
	$(PY) $(H)/sana_query.py --parva $(PARVA) "$(Q)"

exact:
	$(PY) $(H)/sana_query.py --parva $(PARVA) --exact $(K)

normalize:
	$(PY) $(SCRIPTS_DIR)/normalize_verses.py --parva $(PARVA)

attach:
	$(PY) $(SCRIPTS_DIR)/attach_sanskrit.py --parva $(PARVA)

embed:
	$(PY) $(SCRIPTS_DIR)/embed_verses.py --parva $(PARVA)

eval:
	$(PY) $(SCRIPTS_DIR)/eval_golden.py --parva $(PARVA)

fresh-check:
	$(PY) $(H)/sana_fresh.py --check --parva $(PARVA)

fresh-apply:
	$(PY) $(H)/sana_fresh.py --apply --parva $(PARVA)
