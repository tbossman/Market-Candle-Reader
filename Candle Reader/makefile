# Makefile for standalone quant-backtester
SHELL := /bin/bash

# Paths (quoted to support spaces in folder names)
PY := .venv/bin/python
PIP := .venv/bin/pip
CUR := "$(CURDIR)"

# Default target: setup and run
.PHONY: all
all: init venv install run

# Ensure Python packages are recognized & output dir exists
.PHONY: init
init:
	@mkdir -p backtests strategies util out
	@touch backtests/__init__.py strategies/__init__.py util/__init__.py

# Create local virtualenv if missing
.PHONY: venv
venv:
	@test -d .venv || python3 -m venv .venv

# Install dependencies (prefer requirements.txt if present)
.PHONY: install
install: venv
	@$(PIP) install -U pip setuptools wheel
	@if [ -f requirements.txt ]; then \
		$(PIP) install -r requirements.txt ; \
	else \
		$(PIP) install pandas PyYAML ccxt ; \
	fi

# Run backtest with current config.yml
.PHONY: run
run:
	PYTHONPATH=$(CUR) $(PY) -m backtests.run_backtest

# Run with on-the-fly overrides (examples below)
#   make run_env SYMBOL="BTC/USD" TIMEFRAME=5m YEARS=1
.PHONY: run_env
run_env:
	PYTHONPATH=$(CUR) SYMBOL="$(SYMBOL)" TIMEFRAME="$(TIMEFRAME)" YEARS="$(YEARS)" $(PY) -m backtests.run_backtest

# Quick sanity: verify module resolution & show interpreter
.PHONY: doctor
doctor:
	@echo "VENV: $$(realpath .venv 2>/dev/null || echo '(missing)')"
	@echo -n "PYTHON: "; $(PY) -c "import sys; print(sys.executable)" || true
	@echo -n "IMPORT test: "; PYTHONPATH=$(CUR) $(PY) -c "import backtests, strategies, util; print('ok')" || true

# List output artifacts
.PHONY: lsout
lsout:
	@ls -lh out || true

# Clean build/output caches (keeps venv)
.PHONY: clean
clean:
	@rm -rf out/*.csv out/*.json __pycache__ backtests/__pycache__ strategies/__pycache__ util/__pycache__ .pytest_cache .mypy_cache

# Nuke venv too
.PHONY: distclean
distclean: clean
	@rm -rf .venv

# Convenience: reinstall from scratch
.PHONY: reinstall
reinstall: distclean all

.PHONY: cap_sweep
cap_sweep:
	caffeinate -dims $(PY) -m backtests.run_capital_sweep

# Example override:
# make cap_sweep_env INVEST_START=50 INVEST_STOP=500 INVEST_STEP=50 GROWTH_START=0.2 GROWTH_STOP=3.0 GROWTH_STEP=0.1 HOLD_BARS=192
.PHONY: cap_sweep_env
cap_sweep_env:
	PYTHONPATH=$(CUR) INVEST_START="$(INVEST_START)" INVEST_STOP="$(INVEST_STOP)" INVEST_STEP="$(INVEST_STEP)" \
	GROWTH_START="$(GROWTH_START)" GROWTH_STOP="$(GROWTH_STOP)" GROWTH_STEP="$(GROWTH_STEP)" \
	HOLD_BARS="$(HOLD_BARS)" \
	$(PY) -m backtests.run_capital_sweep