.PHONY: check guard fmt-check lint types test eval

UV ?= uv

# The fast check. Same command runs locally, in the stop hook and in CI.
# --locked makes every step fail if uv.lock is missing or out of date.
check: guard fmt-check lint types test

guard:
	$(UV) run --locked python scripts/guard.py

fmt-check:
	$(UV) run --locked ruff format --check .

lint:
	$(UV) run --locked ruff check .

types:
	$(UV) run --locked basedpyright

test:
	$(UV) run --locked pytest -q

# Full evals run on demand on your Mac, never inside the hook.
# No eval set exists yet, so this fails on purpose instead of reporting a false pass.
eval:
	@echo "No eval set yet. This target will run the labeled-set eval once it exists."; exit 1
