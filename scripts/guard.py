"""Guards that make quiet weakening of `make check` fail loudly.

This file is part of the check, so any change to it needs a human review.
It catches accidental or lazy weakening. A determined agent that edits this file too
is stopped only by code-owner review (a later step), not by this script.
"""

from __future__ import annotations

import ast
import hashlib
import os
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
    "S102",
    "S307",
}
FORBIDDEN_RULES = {"SIM105"}  # SIM105 tells you to use contextlib.suppress
SWALLOW_RULE_CODES = r"(BLE\d*|TRY\d*|ERA\d*|SIM\d*|S\d+|B904|PLW1510|TID\d*|E722|RUF100)"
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
    "a file-wide noqa": re.compile(r"#\s*flake8:\s*noqa", re.IGNORECASE),
    "a security-scanner suppression": re.compile(r"#\s*nosec", re.IGNORECASE),
    "a ruff range suppression": re.compile(r"#\s*ruff:\s*(ignore|disable|enable)", re.IGNORECASE),
    "a noqa that silences a no-fallback rule": re.compile(
        r"#\s*noqa\b:?[^#\n]*\b" + SWALLOW_RULE_CODES + r"\b", re.IGNORECASE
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
    for key in ("exclude", "extend-exclude"):
        if key in ruff:
            problems.append(f"ruff '{key}' hides files from the checks")
    for key in (
        "ignore",
        "extend-ignore",
        "per-file-ignores",
        "extend-per-file-ignores",
        "exclude",
        "external",
        "fixable",
        "unfixable",
    ):
        if key in lint:
            problems.append(f"ruff lint '{key}' switches rules off or hides files")
    for key in ("include", "force-exclude", "namespace-packages"):
        if key in ruff:
            problems.append(f"ruff '{key}' changes which files are checked")

    pyright = tool.get("basedpyright", {})
    if pyright.get("typeCheckingMode") not in ALLOWED_TYPING_MODES:
        problems.append("basedpyright typeCheckingMode is too lenient or missing")
    for key in ("exclude", "ignore", "baselineFile"):
        if key in pyright:
            problems.append(f"basedpyright '{key}' hides files from the checks")
    if not {"src", "tests"} <= set(pyright.get("include", [])):
        problems.append("basedpyright include must cover src and tests")
    for key in sorted(set(pyright) - BASEDPYRIGHT_KEYS):
        problems.append(f"basedpyright setting {key!r} is not on the allowed list")
    if "format" in ruff:
        problems.append("ruff [format] settings could skip files; remove them")

    pytest_options = tool.get("pytest", {}).get("ini_options", {})
    if pytest_options.get("xfail_strict") is not True:
        problems.append("pytest xfail_strict must be true")
    if str(pytest_options.get("addopts", "")).strip() != "--strict-markers":
        problems.append("pytest addopts must be exactly --strict-markers")
    for key in sorted(set(pytest_options) - PYTEST_KEYS):
        problems.append(f"pytest setting {key!r} is not on the allowed list")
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
WORKFLOW_SHA256 = "584a4eaf7e4e4536e241e1e546f273cdbf4b547dbf77cf59ac791e1baaf130cd"
ALLOWED_GITHUB_FILES = {
    WORKFLOW,
    ".github/CODEOWNERS",
    ".github/workflows/importance.yml",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/ISSUE_TEMPLATE/feature.md",
    ".github/ISSUE_TEMPLATE/task.md",
    ".github/ISSUE_TEMPLATE/subtask.md",
}
# Templates are read by agents as trusted text, so they are pinned byte for byte like the workflow.
TEMPLATE_SHA256 = {
    ".github/workflows/importance.yml": (
        "087e54b11518d80963f54880c1c6e4acf84fd6d4dd793c8f7195ce6d450c71b7"
    ),
    ".github/PULL_REQUEST_TEMPLATE.md": (
        "9184c79e856cb2b280179b9f9f5fa41c2c6699bf7434128a67d767a6b2cdff12"
    ),
    ".github/ISSUE_TEMPLATE/feature.md": (
        "11b7e01d85260cf66049f60ad631701b50828e6abd46540cbe0e06dfc1d46fa5"
    ),
    ".github/ISSUE_TEMPLATE/task.md": (
        "6a077f7ddcff4c0a2a46db7ff8bdafb4681981ada0f481f02ab3fb5d702b4924"
    ),
    ".github/ISSUE_TEMPLATE/subtask.md": (
        "09fbee29f2bbd9ec9cd2645b3e5f0b23ce05e2050e3b52854c2fe0ee8da73822"
    ),
}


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
    github = root / ".github"
    for path in sorted(github.rglob("*")) if github.is_dir() else []:
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            problems.append(f"{relative}: symbolic links are not allowed in .github")
        elif path.is_file() and relative not in ALLOWED_GITHUB_FILES:
            problems.append(
                f"{relative}: only the workflow, CODEOWNERS and the issue and PR templates "
                "may live in .github"
            )
        elif path.is_file() and relative in TEMPLATE_SHA256:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != TEMPLATE_SHA256[relative]:
                problems.append(
                    f"{relative} differs from the reviewed template; "
                    "a human updates TEMPLATE_SHA256 if intended"
                )
    if github.is_symlink():
        problems.append(".github is a symbolic link")
    return problems


TOP_LEVEL_SKIP = {".venv", ".git", ".uv-cache", ".ruff_cache", ".pytest_cache"}
OTHER_CONFIG_FILES = (
    "pyproject.toml",
    "ruff.toml",
    ".ruff.toml",
    "pyrightconfig.json",
    "pytest.ini",
    ".pytest.ini",
    "tox.ini",
    "setup.cfg",
    "pytest.toml",
)
PYTEST_KEYS = {"testpaths", "pythonpath", "addopts", "xfail_strict"}
BASEDPYRIGHT_KEYS = {
    "include",
    "extraPaths",
    "typeCheckingMode",
    "reportUnnecessaryTypeIgnoreComment",
}


def _in_task_worktree(root: Path, path: Path) -> bool:
    """True for a path inside `.agent/<name>/` when that folder has its own .git entry.

    That is a task worktree, checked by its own guard. Only that one place is skipped, so a .git
    file dropped anywhere else hides nothing; git never tracks a .git path, so CI skips nothing.
    """
    parts = path.relative_to(root).parts
    return (
        len(parts) >= 2
        and parts[0] == ".agent"
        and os.path.lexists(root / ".agent" / parts[1] / ".git")
    )


def _files(root: Path, pattern: str) -> list[Path]:
    found = [
        p
        for p in root.rglob(pattern)
        if p.relative_to(root).parts[0] not in TOP_LEVEL_SKIP and not _in_task_worktree(root, p)
    ]
    return sorted(found)


def _allowlist(root: Path) -> tuple[dict[str, str], list[str]]:
    """Entries look like `path::function#index | reason`. A missing reason is a problem."""
    path = root / ALLOWLIST
    entries: dict[str, str] = {}
    problems: list[str] = []
    if path.is_file():
        for raw in path.read_text().splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            key, _, reason = line.partition("|")
            if len(reason.strip()) < 10:
                problems.append(
                    f"{ALLOWLIST}: entry {key.strip()!r} needs a real reason "
                    "(10+ characters) after '|'"
                )
            else:
                entries[key.strip()] = reason.strip()
    return entries, problems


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


def _is_error_exit(call: ast.Call) -> bool:
    """sys.exit with exactly one literal argument that means failure (non-zero int or a message)."""
    if ast.unparse(call.func) != "sys.exit" or call.keywords or len(call.args) != 1:
        return False
    arg = call.args[0]
    if not isinstance(arg, ast.Constant) or isinstance(arg.value, bool):
        return False
    return (isinstance(arg.value, int) and arg.value != 0) or (
        isinstance(arg.value, str) and bool(arg.value)
    )


def _leaves_early(statements: list[ast.stmt]) -> bool:
    """True if a return, break or continue can end the handler before a later raise."""
    stack: list[ast.AST] = list(statements)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Return | ast.Break | ast.Continue):
            return True
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


def _always_raises(statements: list[ast.stmt]) -> bool:
    """True when the handler cannot return early and its statements end in a raise or error exit."""
    return not _leaves_early(statements) and _ends_in_raise(statements)


def _ends_in_raise(statements: list[ast.stmt]) -> bool:
    for node in statements:
        if isinstance(node, ast.Raise):
            return True
        if isinstance(node, ast.If) and _ends_in_raise(node.body) and _ends_in_raise(node.orelse):
            return True
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and _is_error_exit(node.value)
        ):
            return True
    return False


def check_fallbacks(root: Path) -> list[str]:
    """Handlers must always raise or exit with an error. Python outside scripts/ is all checked."""
    problems: list[str] = []
    allowed, allow_problems = _allowlist(root)
    problems += allow_problems
    used: set[str] = set()
    for notebook in _files(root, "*.ipynb"):
        problems.append(
            f"{notebook.relative_to(root)}: notebooks cannot be checked; do not commit them"
        )
    for path in _files(root, "*.py"):
        relative = path.relative_to(root).as_posix()
        if relative.startswith("scripts/"):
            continue
        try:
            tree = ast.parse(path.read_text(), filename=relative)
        except SyntaxError as error:
            problems.append(f"{relative}: cannot be parsed ({error.msg}), so it cannot be checked")
            continue
        where = _qualname_for(tree)
        handlers = sorted(
            (n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)),
            key=lambda n: (n.lineno, n.col_offset),
        )
        counters: dict[str, int] = {}
        for node in handlers:
            scope = where.get(id(node), "")
            index = counters.get(scope, 0)
            counters[scope] = index + 1
            digest = hashlib.sha1(ast.dump(node).encode()).hexdigest()[:8]
            key = f"{relative}::{scope}#{index}:{digest}"
            if _always_raises(node.body):
                continue
            if key in allowed:
                used.add(key)
                continue
            problems.append(
                f"{relative}:{node.lineno}: exception handler does not always raise "
                f"(a silent fallback); allowlist key would be {key}"
            )
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                problems += _suspicious_call(node, relative)
    problems += [
        f"{ALLOWLIST}: stale entry {key!r} matches no handler"
        for key in sorted(set(allowed) - used)
    ]
    for name in OTHER_CONFIG_FILES:
        for found in _files(root, name):
            if name != "pyproject.toml" or found.parent != root:
                problems.append(
                    f"{found.relative_to(root)} could override the checked configuration"
                )
    for conftest in _files(root, "conftest.py"):
        for node in ast.walk(ast.parse(conftest.read_text())):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("pytest_"):
                name = conftest.relative_to(root)
                problems.append(f"{name}: a pytest hook ({node.name}) could change test results")
    for folder in _files(root, "node_modules"):
        problems.append(f"{folder.relative_to(root)}: node_modules hides code from the linters")
    for folder in _files(root, ".basedpyright"):
        problems.append(f"{folder.relative_to(root)} hides type errors with a baseline")
    return problems


def _suspicious_call(node: ast.Call, relative: str) -> list[str]:
    found: list[str] = []
    func = ast.unparse(node.func)
    risky = func.startswith("subprocess.") or func.endswith("gather")
    for keyword in node.keywords:
        value = keyword.value
        if keyword.arg is None and risky:
            found.append(
                f"{relative}:{node.lineno}: **kwargs hides the check/return_exceptions setting"
            )
        if keyword.arg == "check" and not (isinstance(value, ast.Constant) and value.value is True):
            found.append(f"{relative}:{node.lineno}: check must be the literal True")
        if keyword.arg == "return_exceptions" and not (
            isinstance(value, ast.Constant) and value.value is False
        ):
            found.append(f"{relative}:{node.lineno}: return_exceptions hides failures")
        if (
            keyword.arg == "errors"
            and isinstance(value, ast.Constant)
            and value.value in ("ignore", "replace")
        ):
            found.append(f"{relative}:{node.lineno}: errors={value.value!r} drops data silently")
        if keyword.arg == "action" and isinstance(value, ast.Constant) and value.value == "ignore":
            found.append(f"{relative}:{node.lineno}: ignoring warnings hides problems")
    if func.endswith(("filterwarnings", "simplefilter")) and node.args:
        first = ast.unparse(node.args[0])
        if first in ("'ignore'", '"ignore"'):
            found.append(f"{relative}:{node.lineno}: ignoring warnings hides problems")
    if (
        func.endswith(("decode", "encode"))
        and len(node.args) >= 2
        and ast.unparse(node.args[1]) in ("'ignore'", '"ignore"', "'replace'", '"replace"')
    ):
        found.append(f"{relative}:{node.lineno}: dropping bad data silently")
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
