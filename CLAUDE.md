# Rules for agents in this repo

- Work on a branch named `agent/<issue-number>-<slug>`; never push to main.
- `make check` must pass before you stop. Do not edit it, `scripts/`, `pyproject.toml`, `.github/` or `PROTECTED` to make it pass: those need a human.
- Write a test that fails first, then the fix. No skipped, xfail or `assert True` tests.
- If you are stuck or need a decision, print a line starting with `NEED INPUT`.
- When something goes wrong that a guard should have caught, say so; a lesson note will be written.
- Comments explain why, briefly. Never leave code in comments (the linter fails it). Do not use a comment to excuse a workaround: fix it, or open an issue. Reasons and trade-offs go in the issue plan or a decision note; docstrings stay.
- No silent fallbacks: an exception handler must raise. Do not return a default, `pass`, or log-and-continue to hide a failure, and do not use `contextlib.suppress`, `check=False`, `errors="ignore"` or `return_exceptions=True`. Never add a `noqa` for the no-fallback rules; the guard rejects it.
