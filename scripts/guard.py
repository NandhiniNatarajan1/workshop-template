"""Guards that make quiet weakening of `make check` fail loudly.

This file is part of the check, so any change to it needs a human review.
It catches accidental or lazy weakening. A determined agent that edits this file too
is stopped only by code-owner review (a later step), not by this script.
"""

from __future__ import annotations

import hashlib
import re
import sys
import tomllib
from pathlib import Path

REQUIRED_TARGETS = ("guard", "fmt-check", "lint", "types", "test")
REQUIRED_RULES = {"E", "F", "I", "B", "UP", "PGH", "PT", "RUF100"}
ALLOWED_TYPING_MODES = {"standard", "strict", "recommended", "all"}
MIN_TESTS = 1

# Patterns that quietly hollow out the checks. Ignore comments that name a specific
# rule code are allowed on purpose and are not listed here.
FORBIDDEN_IN_CODE: dict[str, re.Pattern[str]] = {
    "skipped or expected-failure test": re.compile(r"pytest\.mark\.(skip|xfail)\b"),
    "a test that asserts True": re.compile(r"\bassert\s+True\b"),
    "a file-level pyright setting": re.compile(
        r"#\s*pyright:\s*(basic|standard|strict|off|report\w+)"
    ),
    "a file-level ruff noqa": re.compile(r"#\s*ruff:\s*noqa"),
    "formatter switched off": re.compile(r"#\s*fmt:\s*(off|skip)"),
}


def check_makefile(root: Path) -> list[str]:
    problems: list[str] = []
    text = (root / "Makefile").read_text()
    match = re.search(r"^check:(.*)$", text, re.MULTILINE)
    if match is None:
        problems.append("Makefile has no 'check:' target")
    else:
        prerequisites = match.group(1).split()
        for target in REQUIRED_TARGETS:
            if target not in prerequisites:
                problems.append(f"Makefile 'check:' no longer runs '{target}'")
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.startswith("\t"):
            continue
        command = line.strip()
        if command.startswith(("-", "@-")):
            problems.append(f"Makefile line {number}: a leading '-' ignores failures")
        if re.search(r"\|\|\s*(true|:)\s*$|;\s*(true|:)\s*$", command):
            problems.append(f"Makefile line {number}: the command swallows failures")
    return problems


def check_pyproject(root: Path) -> list[str]:
    problems: list[str] = []
    config = tomllib.loads((root / "pyproject.toml").read_text())
    tool = config.get("tool", {})

    ruff = tool.get("ruff", {})
    lint = ruff.get("lint", {})
    missing = REQUIRED_RULES - set(lint.get("select", []))
    if missing:
        problems.append(f"ruff lint is missing rules: {sorted(missing)}")
    for key in ("exclude", "extend-exclude"):
        if key in ruff:
            problems.append(f"ruff '{key}' hides files from the checks")
    for key in ("ignore", "extend-ignore", "per-file-ignores", "extend-per-file-ignores"):
        if key in lint:
            problems.append(f"ruff lint '{key}' switches rules off")

    pyright = tool.get("basedpyright", {})
    if pyright.get("typeCheckingMode") not in ALLOWED_TYPING_MODES:
        problems.append("basedpyright typeCheckingMode is too lenient or missing")
    for key in ("exclude", "ignore"):
        if key in pyright:
            problems.append(f"basedpyright '{key}' hides files from the checks")

    pytest_options = tool.get("pytest", {}).get("ini_options", {})
    if pytest_options.get("xfail_strict") is not True:
        problems.append("pytest xfail_strict must be true")
    if "--strict-markers" not in str(pytest_options.get("addopts", "")):
        problems.append("pytest addopts must include --strict-markers")
    testpaths = pytest_options.get("testpaths", [])
    if not testpaths:
        problems.append("pytest testpaths is empty")
    for path in testpaths:
        if not (root / path).is_dir():
            problems.append(f"pytest testpath '{path}' does not exist")
    return problems


def check_code(root: Path) -> list[str]:
    problems: list[str] = []
    test_count = 0
    for folder in ("src", "tests", "scripts"):
        for path in sorted((root / folder).rglob("*.py")):
            text = path.read_text()
            if folder != "scripts":
                for label, pattern in FORBIDDEN_IN_CODE.items():
                    if pattern.search(text):
                        problems.append(f"{path.relative_to(root)}: {label}")
            if folder == "tests" and path.name.startswith("test_"):
                test_count += len(re.findall(r"^\s*def test_", text, re.MULTILINE))
    if test_count < MIN_TESTS:
        problems.append(f"only {test_count} tests found, expected at least {MIN_TESTS}")
    return problems


WORKFLOW = ".github/workflows/check.yml"
# The CI gate is pinned byte for byte. Regex checks on YAML are too easy to get around
# (env overrides, job names, triggers, a second workflow). Changing the workflow on purpose
# means updating this hash, which is why this file needs human review.
WORKFLOW_SHA256 = "fa46b9fdc9442a3cbb81a1d29429a7353c49b8f01b65ee5dfd056db989a0c9fc"
ALLOWED_GITHUB_FILES = {WORKFLOW, ".github/CODEOWNERS"}


def check_workflows(root: Path) -> list[str]:
    """The CI gate must be exactly the reviewed workflow, and the only automation."""
    problems: list[str] = []
    main_file = root / WORKFLOW
    if not main_file.is_file():
        return [f"{WORKFLOW} is missing"]
    digest = hashlib.sha256(main_file.read_bytes()).hexdigest()
    if digest != WORKFLOW_SHA256:
        problems.append(
            f"{WORKFLOW} differs from the reviewed version; if the change is intended, "
            "a human updates WORKFLOW_SHA256 in scripts/guard.py"
        )
    for path in sorted((root / ".github").rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_file() and relative not in ALLOWED_GITHUB_FILES:
            problems.append(f"{relative}: only {WORKFLOW} and CODEOWNERS may live in .github")
    return problems


def run(root: Path) -> list[str]:
    return check_makefile(root) + check_pyproject(root) + check_code(root) + check_workflows(root)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = run(root)
    for problem in problems:
        print(f"guard: {problem}")
    if problems:
        print(f"guard: {len(problems)} problem(s). Fix them or ask the owner to review.")
        return 1
    print("guard: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
