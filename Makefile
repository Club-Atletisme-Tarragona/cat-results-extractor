.PHONY: help venv process/all extract/remote extract test quality-gate

# Prefer the repo-local venv (it carries xlrd) and fall back to the system
# interpreter when the venv has not been created yet.
PYTHON := $(shell test -x .venv/bin/python && echo .venv/bin/python || echo python3)

help:
	@echo "Cat Results Extractor - Makefile Utilities"
	@echo ""
	@echo "Targets:"
	@echo "  make venv                     Create .venv and install requirements.txt"
	@echo "  make process/all              Process all PDFs from federació XLS"
	@echo "  make extract/remote URL=<>     Download and extract a remote PDF"
	@echo "  make extract FILE=<>           Extract from a local PDF"
	@echo "  make test                      Run the test suite (unittest discover)"
	@echo "  make quality-gate              Quality gate on changed JSONs (APPLY=1 to apply)"

venv:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.txt

# Uses $(PYTHON): .venv/bin/python when present, else python3.
# process_all.py needs xlrd, which only the venv provides on PEP 668 systems.
test:
	python3 -m unittest discover -s tests -v

# Quality gate for the weekly flow (odd/tasks/new-data-quality-gate.md).
# Dry-run by default over working-tree-changed season JSONs; APPLY=1 writes
# the quarantine files and rewrites the gated JSONs.
quality-gate:
	$(PYTHON) scripts/quality_gate.py --changed $(if $(filter 1,$(APPLY)),--apply,)

process/all:
	$(PYTHON) process_all.py

extract/remote:
ifndef URL
	$(error Usage: make extract/remote URL=<pdf_url>)
endif
	@TMPDIR=$$(mktemp -d) && \
	PDF=$$TMPDIR/$$(basename $(URL)) && \
	curl -sL "$(URL)" -o "$$PDF" && \
	python3 extract_catt.py "$$PDF" && \
	JSON=$$(echo "$$PDF" | sed 's/\.pdf$$/.json/') && \
	if [ -f "$$JSON" ]; then \
		DEST=$$(python3 scripts/move_json_to_season.py "$$JSON"); \
		echo "JSON saved to: $$DEST"; \
	else \
		echo "No JSON generated (no CATT athletes found or extraction error)"; \
	fi && \
	rm -rf $$TMPDIR

extract:
ifndef FILE
	$(error Usage: make extract FILE=<local_pdf_path>)
endif
	python3 extract_catt.py "$(FILE)" && \
	JSON=$$(echo "$(FILE)" | sed 's/\.pdf$$/.json/') && \
	if [ -f "$$JSON" ]; then \
		DEST=$$(python3 scripts/move_json_to_season.py "$$JSON"); \
		echo "JSON saved to: $$DEST"; \
	fi
