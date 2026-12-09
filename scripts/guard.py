"""Guards that make quiet weakening of `make check` fail loudly.

This file is part of the check, so any change to it needs a human review.
It catches accidental or lazy weakening. A determined agent that edits this file too
is stopped only by code-owner review (a later step), not by this script.
"""

from __future__ import annotations

import ast
import hashlib
import re
import sys
import tomllib
from pathlib import Path

REQUIRED_TARGETS = ("guard", "fmt-check", "lint", "types", "test")
REQUIRED_RULES = {
    "E",
    "F",
    "I",
    "B",
    "UP",
    "PGH",
    "PT",
    "RUF100",
    "E722",
    "BLE001",
    "S110",
    "S112",
    "B904",
    "TRY002",
    "TRY201",
    "TRY203",
    "TRY300",
    "TRY301",
    "TRY400",
    "TRY401",
    "PLW1510",
    "ERA001",
    "TID251",
}
FORBIDDEN_RULES = {"SIM105"}  # SIM105 tells you to use contextlib.suppress
SWALLOW_RULE_CODES = r"(BLE\d*|S110|S112|E722|TRY\d*|ERA\d*|SIM105|TID251)"
ALLOWLIST = "scripts/fallback_allowlist.txt"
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
    "a file-wide noqa": re.compile(r"#\s*flake8:\s*noqa"),
    "a security-scanner suppression": re.compile(r"#\s*nosec"),
    "a noqa that silences a no-fallback rule": re.compile(
        r"#\s*noqa\b:?[^#\n]*\b" + SWALLOW_RULE_CODES + r"\b"
    ),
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
    selected = set(lint.get("select", []))
    missing = REQUIRED_RULES - selected
    if missing:
        problems.append(f"ruff lint is missing rules: {sorted(missing)}")
    for code in sorted(FORBIDDEN_RULES & selected):
        problems.append(f"ruff lint must not select {code}")
    if lint.get("flake8-bandit", {}).get("check-typed-exception") is not True:
        problems.append("ruff flake8-bandit check-typed-exception must be true")
    banned = lint.get("flake8-tidy-imports", {}).get("banned-api", {})
    if "contextlib.suppress" not in banned:
        problems.append("ruff must ban contextlib.suppress through flake8-tidy-imports banned-api")
    if "extend" in ruff:
        problems.append("ruff 'extend' pulls settings from another file")
    for name in ("ruff.toml", ".ruff.toml"):
        for found in root.rglob(name):
            if ".venv" not in found.parts and ".git" not in found.parts:
                problems.append(f"{found.relative_to(root)} would override pyproject.toml")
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


def _allowlist(root: Path) -> set[str]:
    path = root / ALLOWLIST
    if not path.is_file():
        return set()
    lines = [x.strip() for x in path.read_text().splitlines()]
    return {x for x in lines if x and not x.startswith("#")}


def _qualname_for(tree: ast.AST) -> dict[int, str]:
    names: dict[int, str] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = prefix
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = f"{prefix}.{child.name}" if prefix else child.name
            names[id(child)] = inner
            visit(child, inner)

    visit(tree, "")
    return names


def check_fallbacks(root: Path) -> list[str]:
    """Exception handlers must raise; some calls quietly hide failures. Allowlist is human-only."""
    problems: list[str] = []
    allowed = _allowlist(root)
    for folder in ("src", "tests"):
        for path in sorted((root / folder).rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            try:
                tree = ast.parse(path.read_text(), filename=relative)
            except SyntaxError as error:
                problems.append(
                    f"{relative}: cannot be parsed ({error.msg}), so it cannot be checked"
                )
                continue
            where = _qualname_for(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    reraises = any(isinstance(n, ast.Raise) for b in node.body for n in ast.walk(b))
                    key = f"{relative}::{where.get(id(node), '')}"
                    if not reraises and key not in allowed:
                        problems.append(
                            f"{relative}:{node.lineno}: exception handler does not raise "
                            "(a silent fallback)"
                        )
                elif isinstance(node, ast.Call):
                    problems += _suspicious_call(node, relative)
    return problems


def _suspicious_call(node: ast.Call, relative: str) -> list[str]:
    found: list[str] = []
    for keyword in node.keywords:
        value = keyword.value
        if keyword.arg == "check" and isinstance(value, ast.Constant) and value.value is False:
            found.append(f"{relative}:{node.lineno}: check=False hides a failed command")
        if (
            keyword.arg == "return_exceptions"
            and isinstance(value, ast.Constant)
            and value.value is True
        ):
            found.append(f"{relative}:{node.lineno}: return_exceptions=True hides failures")
        if keyword.arg == "errors" and isinstance(value, ast.Constant) and value.value == "ignore":
            found.append(f"{relative}:{node.lineno}: errors='ignore' drops data silently")
    func = ast.unparse(node.func)
    if (
        func.endswith("filterwarnings")
        and node.args
        and ast.unparse(node.args[0]) in ("'ignore'", '"ignore"')
    ):
        found.append(f"{relative}:{node.lineno}: ignoring warnings hides problems")
    return found


def run(root: Path) -> list[str]:
    return (
        check_makefile(root)
        + check_pyproject(root)
        + check_code(root)
        + check_workflows(root)
        + check_fallbacks(root)
    )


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
