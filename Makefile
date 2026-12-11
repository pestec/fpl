# fpl-intel - run `make help` for targets.
# Recipes are kept to plain `uv ...` commands so they work under both cmd.exe (Windows make)
# and sh (Linux cloud runs). Pipeline targets fail loudly until their phase implements them.

.DEFAULT_GOAL := help
.PHONY: help setup test test-fast lint fmt ingest ingest-team ingest-daily build project sim log-predictions repro holdout scoreboard report grade backtest app

help:
	@echo Targets:
	@echo   setup      install dependencies with uv
	@echo   test       full pytest suite
	@echo   test-fast  pytest without slow tests, stop at first failure (used by the edit hook)
	@echo   lint       ruff check + format check
	@echo   fmt        ruff fix + format
	@echo   ingest     pull sources into data/bronze            (phase 1)
	@echo   ingest-team   bootstrap + one/more teams: make ingest-team TEAM=1,2
	@echo   ingest-daily  snapshot bootstrap + fixtures only       (phase 1)
	@echo   build      bronze to silver to gold features        (phase 1)
	@echo   project    team ratings + player projections        (phase 2)
	@echo   sim        Monte Carlo simulation                   (phase 2)
	@echo   log-predictions  log a projection run into gold.predictions: make log-predictions RUN=<id> (default: latest eligible, next GW)
	@echo   repro      GW13 model vs reference table, offline extract (phase 2; bonus.scale=0 profile; SETS="bonus.scale=1")
	@echo   holdout    hold-out backtest GW6-12, read-only (SILVER= FROM= TO= SEED= OUT= SIMS= VARIANTS= BASELINE=)
	@echo   scoreboard launch scoreboard vs ADR 0005, read-only (SILVER= BRONZE= FROM= TO= SEED= BOOT= EVAL= OUT=)
	@echo   report     optimisers + weekly Markdown report      (phase 3)
	@echo   app        Streamlit dashboard                      (phase 3)
	@echo   grade      grade last GW predictions, scorecard     (phase 4)
	@echo   backtest   backtest champion vs challenger          (phase 4)

setup:
	uv sync

test:
	uv run pytest -q -n auto

test-fast:
	uv run pytest -m "not slow" -x -q -n auto

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .

# --- pipeline (stubs until implemented) -------------------------------------
ingest:
	uv run python -m fpl_intel.ingest.fpl_api --mode full $(if $(TEAM),--team $(TEAM))
ingest-team:
	uv run python -m fpl_intel.ingest.fpl_api --mode team $(if $(TEAM),--team $(TEAM))
ingest-daily:
	uv run python -m fpl_intel.ingest.fpl_api --mode daily
build:
	uv run python -m fpl_intel.transform.build $(if $(TEAM),--team $(TEAM))
project:
	uv run python -m fpl_intel.transform.gold.cli project $(if $(GW),--gw $(GW))
sim:
	uv run python -m fpl_intel.transform.gold.cli sim $(if $(GW),--gw $(GW)) $(if $(TEAM),--team $(TEAM))
log-predictions:
	uv run python -m fpl_intel.learn.predlog $(if $(RUN),--run $(RUN)) $(if $(GW),--gw $(GW))
repro:
	uv run python -m fpl_intel.models.reference_check --silver tests/fixtures/gw13 $(if $(SIMS),--sims $(SIMS)) $(if $(SEED),--seed $(SEED)) $(foreach s,$(SETS),--set $(s))
holdout:
	uv run python -m fpl_intel.learn.holdout $(if $(SILVER),--silver $(SILVER)) $(if $(FROM),--from $(FROM)) $(if $(TO),--to $(TO)) $(if $(SEED),--seed $(SEED)) $(if $(OUT),--out $(OUT)) $(if $(SIMS),--sims $(SIMS)) $(if $(VARIANTS),--variants $(VARIANTS)) $(if $(BASELINE),--baseline $(BASELINE))
scoreboard:
	uv run python -m fpl_intel.learn.scoreboard $(if $(SILVER),--silver $(SILVER)) $(if $(BRONZE),--bronze $(BRONZE)) $(if $(FROM),--from $(FROM)) $(if $(TO),--to $(TO)) $(if $(SEED),--seed $(SEED)) $(if $(BOOT),--boot $(BOOT)) $(if $(EVAL),--eval $(EVAL)) $(if $(OUT),--out $(OUT))
report:
	$(error make report: not implemented yet - phase 3)
app:
	uv run streamlit run app/Home.py --browser.gatherUsageStats false
grade:
	$(error make grade: not implemented yet - phase 4)
backtest:
	$(error make backtest: not implemented yet - phase 4)
