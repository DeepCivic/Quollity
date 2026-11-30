# Quollity — command surface.
#
# Each target wraps one documented step (README.md, PROVENANCE.md) and adds nothing of its
# own. There is deliberately no `test` or `lint` target: this repo has no test suite of its
# own, and the vendored projects keep theirs under packages/. `smoke` only proves the
# packages import and the CLIs start — it is not a substitute.

# bash, because `provenance` uses process substitution.
SHELL := bash
UV ?= uv
VENV ?= .venv

# The check tooling lives outside .venv/ (decision 11): semgrep pins opentelemetry-* to
# ~=1.37, which downgrades the MLflow install, and `uv sync` removes anything not in the
# lock. `uv tool install` gives each tool its own interpreter under $(TOOLS_DIR)/envs with
# a shim in $(TOOLS_DIR)/bin; the two are separate because uv treats every entry of the
# tool directory as a tool. Both are gitignored.
TOOLS_DIR ?= .tools
export UV_TOOL_DIR := $(CURDIR)/$(TOOLS_DIR)/envs
export UV_TOOL_BIN_DIR := $(CURDIR)/$(TOOLS_DIR)/bin

# Tool shims first, then .venv/bin, so targets find the CLIs without activation. A missing
# directory is a no-op to prepend.
export PATH := $(UV_TOOL_BIN_DIR):$(CURDIR)/$(VENV)/bin:$(PATH)

.PHONY: sync smoke provenance upstream-diff setup-tools setup-cloud hook check verify scan

# Exact pins, matching .pre-commit-config.yaml and the CI workflow. All three were
# confirmed to exist on PyPI on 2026-11-13.
TOOLS := pre-commit==4.6.1 semgrep==1.171.0 detect-secrets==1.5.0

setup-tools: ## Install the pinned check tooling into $(TOOLS_DIR)/, one env per tool (needs the network)
	@set -e; for t in $(TOOLS); do $(UV) tool install "$$t"; done

# SkyPilot for the cloud job backend (decision 61), as a tool in its own env like the check tooling:
# it pins click below 8.2, which transformers cannot share. Pick the providers you use, e.g.
# `make setup-cloud CLOUD_PROVIDERS=runpod,aws`; run it again to change them.
SKYPILOT := skypilot==0.14.2
CLOUD_PROVIDERS ?= runpod,vast

setup-cloud: ## Install SkyPilot for cloud jobs into $(TOOLS_DIR)/, its own env (needs the network)
	$(UV) tool install --reinstall "$(subst ==,[$(CLOUD_PROVIDERS)]==,$(SKYPILOT))"

hook: ## Install the commit hook (bypassable with --no-verify; CI re-runs the same checks)
	pre-commit install

check: ## Run every commit-time hook over the whole tree
	pre-commit run --all-files

verify: ## Prove each rule fires on its vulnerable fixtures and stays silent on the safe ones
	semgrep --test --metrics=off --config controls/rules controls/tests

scan: ## Scan our own code (src/) for unsafe deserialisation. Never packages/.
	semgrep scan --error --metrics=off --quiet --config controls/rules/deserialisation.yaml src/

sync: ## Editable install of quollity, dvc and mlflow from packages/ (needs the network)
	$(UV) sync

smoke: ## Prove the CLIs start and the package imports. Not a test suite.
	dvc --version
	mlflow --version
	python -c "import quollity; print(quollity.versions())"

# Compares the set of 40-hex SHAs for the *vendored* upstreams across the three places that
# state them. Each file is narrowed to the lines that name vendored code, because
# PROVENANCE.md and NOTICE also carry the SHA of content merely derived from runwAI, which
# is a different kind of commit and legitimately absent from src/quollity/__init__.py.
# Comparing sets rather than per-project lines keeps this stable if a file is reformatted.
provenance: ## Check vendored upstream SHAs agree across PROVENANCE.md, NOTICE and __init__.py
	@set -eu; \
	ref=$$(grep -E '"commit"' src/quollity/__init__.py | grep -Eo '\b[0-9a-f]{40}\b' | sort -u); \
	[ -n "$$ref" ] || { echo "FAIL: no vendored SHAs found in src/quollity/__init__.py"; exit 1; }; \
	for spec in 'PROVENANCE.md|^\| `packages/' 'NOTICE|(forked|vendored) at'; do \
	  f=$${spec%%|*}; pat=$${spec#*|}; \
	  got=$$(grep -E "$$pat" "$$f" | grep -Eo '\b[0-9a-f]{40}\b' | sort -u); \
	  if [ "$$got" != "$$ref" ]; then \
	    echo "FAIL: $$f names different vendored commits than src/quollity/__init__.py"; \
	    diff <(printf '%s\n' "$$ref") <(printf '%s\n' "$$got") || true; exit 1; \
	  fi; \
	done; \
	echo "OK: $$(printf '%s\n' "$$ref" | wc -l) vendored upstream SHAs agree across PROVENANCE.md, NOTICE, src/quollity/__init__.py"

# Recipe is PROVENANCE.md "Pulling in upstream changes". Clones at the *current* tip, so a
# non-empty diff includes upstream drift since the pinned SHA, not just our own changes —
# read it as "what differs from upstream today", and see PROVENANCE.md for what is ours.
UP_TMP ?= $(or $(TMPDIR),/tmp)/quollity-upstream
upstream-diff: ## Shallow-clone dvc and mlflow and diff against packages/ (needs the network)
	@set -eu; rm -rf "$(UP_TMP)"; mkdir -p "$(UP_TMP)"; \
	git clone --depth 1 https://github.com/iterative/dvc "$(UP_TMP)/dvc"; \
	git clone --depth 1 https://github.com/mlflow/mlflow "$(UP_TMP)/mlflow"; \
	diff -ru --exclude=.git packages/dvc "$(UP_TMP)/dvc" || true; \
	diff -ru --exclude=.git packages/mlflow "$(UP_TMP)/mlflow" || true
