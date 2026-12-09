"""Fail a pull request that is too big to review: `python scripts/pr_size.py <base-ref>`.

Counts added plus deleted lines over the whole PR (base...HEAD, not per commit), excluding only
uv.lock. A binary file counts as the whole cap. Also caps the size of the diff in bytes.
A larger PR is allowed only if `.size-exempt` already exists on the BASE branch, so a PR cannot
exempt itself. Small tasks are the point: split big work into sub-issues.
"""

from __future__ import annotations

import subprocess
import sys

MAX_LINES = 400
MAX_BYTES = 40_000
EXEMPT_FILE = ".size-exempt"
EXCLUDE = ":(exclude)uv.lock"


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], capture_output=True, encoding="utf-8", check=True)
    return done.stdout


def changed_lines(base: str) -> int:
    total = 0
    for line in git(
        "diff", "--numstat", "--no-renames", f"{base}...HEAD", "--", ".", EXCLUDE
    ).splitlines():
        added, deleted, _name = line.split("\t", 2)
        total += MAX_LINES if added == "-" else int(added) + int(deleted)
    return total


def diff_bytes(base: str) -> int:
    return len(git("diff", "--no-renames", "-U0", f"{base}...HEAD", "--", ".", EXCLUDE).encode())


def base_has_exemption(base: str) -> bool:
    found = subprocess.run(
        ["git", "cat-file", "-e", f"{base}:{EXEMPT_FILE}"], capture_output=True, check=False
    )
    return found.returncode == 0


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
