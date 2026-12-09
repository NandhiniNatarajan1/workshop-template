# Rules for agents in this repo

- Work on a branch named `agent/<issue-number>-<slug>`; never push to main.
- `make check` must pass before you stop. Do not edit it, `scripts/`, `pyproject.toml`, `.github/` or `PROTECTED` to make it pass: those need a human.
- Write a test that fails first, then the fix. No skipped, xfail or `assert True` tests.
- If you are stuck or need a decision, print a line starting with `NEED INPUT`.
- When something goes wrong that a guard should have caught, say so; a lesson note will be written.
