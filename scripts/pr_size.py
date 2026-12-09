"""Fail a pull request that is too big to review: `python scripts/pr_size.py <base-ref>`.

Counts added plus deleted lines over the whole PR (base...HEAD, not per commit), excluding only
uv.lock. A binary file counts as the whole cap. Also caps the size of the diff in bytes.
A larger PR is allowed only if `.size-exempt` already exists on the BASE branch, so a PR cannot
exempt itself. Small tasks are the point: split big work into sub-issues.
"""

from __future__ import annotations

import os
import subprocess
import sys

MAX_LINES = 400
MAX_BYTES = 40_000
EXEMPT_FILE = ".size-exempt"
EXCLUDE = ":(exclude)uv.lock"


ENV = {"GIT_ATTR_NOSYSTEM": "1", "GIT_CONFIG_NOSYSTEM": "1"}
# --text counts every file as text, whatever .gitattributes or a NUL byte says, so a binary
# or a file marked -diff cannot hide its size. Attributes files are switched off as well.
DIFF = [
    "-c",
    "core.attributesFile=/dev/null",
    "diff",
    "--text",
    "--no-ext-diff",
    "--no-textconv",
    "--no-renames",
]


def git(*args: str) -> bytes:
    done = subprocess.run(
        ["git", *args], capture_output=True, check=True, env={**os.environ, **ENV}
    )
    return done.stdout


def changed_lines(base: str) -> int:
    out = git(*DIFF, "--numstat", f"{base}...HEAD", "--", ".", EXCLUDE).decode("utf-8", "replace")
    total = 0
    for line in out.splitlines():
        added, deleted, _name = line.split("\t", 2)
        total += MAX_LINES + 1 if added == "-" else int(added) + int(deleted)
    return total


def diff_bytes(base: str) -> int:
    return len(git(*DIFF, "-U0", f"{base}...HEAD", "--", ".", EXCLUDE))


def base_has_exemption(base: str) -> bool:
    """The exemption counts only as a regular file on the base branch, not a folder or a symlink."""
    probe = subprocess.run(
        ["git", "ls-tree", base, "--", EXEMPT_FILE], capture_output=True, text=True, check=True
    )
    return probe.stdout.startswith("100644 blob ")


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: pr_size.py <base-ref>", file=sys.stderr)
        return 2
    base = sys.argv[1]
    lines, size = changed_lines(base), diff_bytes(base)
    print(f"pr_size: {lines} lines changed (cap {MAX_LINES}), {size} bytes (cap {MAX_BYTES})")
    if lines <= MAX_LINES and size <= MAX_BYTES:
        return 0
    if base_has_exemption(base):
        print(f"pr_size: over the cap, but {EXEMPT_FILE} exists on {base}")
        return 0
    print("pr_size: too big. Split the work into smaller tasks (sub-issues).", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
