"""Break-it-on-purpose tests: every no-silent-fallback rule must actually fail."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import guard

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "template_project"


def _copy_repo(destination: Path) -> Path:
    for name in ("Makefile", "pyproject.toml"):
        shutil.copy(ROOT / name, destination / name)
    for folder in ("src", "tests", "scripts", ".github"):
        shutil.copytree(
            ROOT / folder, destination / folder, ignore=shutil.ignore_patterns("__pycache__")
        )
    return destination


def _with_module(tmp_path: Path, code: str) -> Path:
    repo = _copy_repo(tmp_path)
    (repo / "src" / PACKAGE / "bad.py").write_text(code)
    return repo


NOQA = "# no" + "qa"


def src(*lines: str) -> str:
    return "\n".join(lines) + "\n"


SWALLOWERS = {
    "handler that only passes": src(
        "def f():", "    try:", "        g()", "    except Exception:", "        pass"
    ),
    "handler that returns a default": src(
        "def f():",
        "    try:",
        "        return g()",
        "    except ValueError:",
        "        return None",
    ),
    "handler that only logs": src(
        "def f():", "    try:", "        g()", "    except OSError as e:", "        print(e)"
    ),
}
HIDERS = {
    "check=False": src("import subprocess", "subprocess.run(['x'], check=False)"),
    "return_exceptions": src(
        "import asyncio", "async def f():", "    await asyncio.gather(g(), return_exceptions=True)"
    ),
    "errors ignore": src("def f():", "    return open('x', errors='ignore')"),
    "ignoring warnings": src("import warnings", "warnings.filterwarnings('ignore')"),
}


@pytest.mark.parametrize("code", SWALLOWERS.values(), ids=SWALLOWERS.keys())
def test_guard_flags_a_handler_that_does_not_raise(tmp_path: Path, code: str) -> None:
    problems = guard.run(_with_module(tmp_path, code))
    assert any("does not always raise" in problem for problem in problems)


@pytest.mark.parametrize("code", HIDERS.values(), ids=HIDERS.keys())
def test_guard_flags_calls_that_hide_failures(tmp_path: Path, code: str) -> None:
    assert guard.run(_with_module(tmp_path, code)) != []


def test_a_handler_that_re_raises_is_fine(tmp_path: Path) -> None:
    code = src(
        "def f():",
        "    try:",
        "        g()",
        "    except OSError as error:",
        "        raise SystemExit(1) from error",
    )
    assert guard.run(_with_module(tmp_path, code)) == []


def _key_for(repo: Path) -> str:
    message = next(p for p in guard.run(repo) if "allowlist key would be" in p)
    return message.rsplit("allowlist key would be ", 1)[1]


def test_an_allowlisted_handler_is_accepted(tmp_path: Path) -> None:
    repo = _with_module(tmp_path, SWALLOWERS["handler that only passes"])
    allowlist = repo / "scripts" / "fallback_allowlist.txt"
    key = _key_for(repo)
    allowlist.write_text(f"{key} | the optional dependency may be missing\n")
    assert guard.run(repo) == []
    allowlist.write_text(f"{key}\n")
    assert any("needs a real reason" in problem for problem in guard.run(repo))
    allowlist.write_text(f"{key} | short\n")
    assert any("needs a real reason" in problem for problem in guard.run(repo))
    allowlist.write_text(
        f"{key} | the optional dependency may be missing\nsrc/x.py::g#0:00000000 | stale entry\n"
    )
    assert any("stale entry" in problem for problem in guard.run(repo))


def test_an_allowlist_entry_is_bound_to_the_handler_it_was_written_for(tmp_path: Path) -> None:
    repo = _with_module(tmp_path, SWALLOWERS["handler that only passes"])
    key = _key_for(repo)
    (repo / "scripts" / "fallback_allowlist.txt").write_text(
        f"{key} | the optional dependency may be missing\n"
    )
    swapped = src(
        "def f():", "    try:", "        g()", "    except Exception:", "        return 'DEFAULT'"
    )
    (repo / "src" / PACKAGE / "bad.py").write_text(swapped)
    problems = guard.run(repo)
    assert any("does not always raise" in p for p in problems)
    assert any("stale entry" in p for p in problems)


@pytest.mark.parametrize(
    "line",
    [
        f"x = 1  {NOQA}: BLE001",
        f"x = 1  {NOQA}: S110, E501",
        f"x = 1  {NOQA}: TRY003",
        f"x = 1  {NOQA}: ERA001",
        "# flake8" + ": noqa",
        "x = 1  # no" + "sec",
    ],
)
def test_guard_flags_suppressions_of_the_fallback_rules(tmp_path: Path, line: str) -> None:
    assert guard.run(_with_module(tmp_path, line + "\n")) != []


def test_a_noqa_for_an_unrelated_rule_is_still_allowed(tmp_path: Path) -> None:
    assert guard.run(_with_module(tmp_path, f"import os  {NOQA}: F401\n")) == []


def _edit_config(repo: Path, old: str, new: str) -> None:
    config = repo / "pyproject.toml"
    assert old in config.read_text()
    config.write_text(config.read_text().replace(old, new))


def test_guard_flags_a_dropped_fallback_rule(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    _edit_config(repo, '"BLE001", ', "")
    assert any("BLE001" in problem for problem in guard.run(repo))


def test_guard_flags_sim105(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    _edit_config(repo, '"ERA001",', '"ERA001", "SIM105",')
    assert any("SIM105" in problem for problem in guard.run(repo))


def test_guard_flags_a_dropped_contextlib_ban_and_typed_exception_check(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    _edit_config(repo, "check-typed-exception = true", "check-typed-exception = false")
    assert any("check-typed-exception" in problem for problem in guard.run(repo))
    repo2 = _copy_repo(tmp_path / "b") if (tmp_path / "b").mkdir() is None else repo
    _edit_config(repo2, '"contextlib.suppress".msg', '"contextlib.other".msg')
    assert any("contextlib.suppress" in problem for problem in guard.run(repo2))


@pytest.mark.parametrize("name", ["ruff.toml", ".ruff.toml"])
def test_guard_flags_a_ruff_file_that_would_override_the_config(tmp_path: Path, name: str) -> None:
    repo = _copy_repo(tmp_path)
    (repo / "src" / PACKAGE / name).write_text("[lint]\nselect = []\n")
    assert any("override" in problem for problem in guard.run(repo))


def test_guard_flags_a_ruff_extend_key(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    _edit_config(repo, "[tool.ruff]\n", '[tool.ruff]\nextend = "other.toml"\n')
    assert any("extend" in problem for problem in guard.run(repo))


RUFF_SNIPPETS = {
    "E722": "try:\n    pass\nexcept:\n    pass\n",
    "BLE001": "try:\n    pass\nexcept Exception:\n    print(1)\n",
    "S110": "try:\n    pass\nexcept Exception:\n    pass\n",
    "S112": "for i in range(2):\n    try:\n        pass\n    except Exception:\n        continue\n",
    "TID251": "import contextlib\nwith contextlib.suppress(KeyError):\n    pass\n",
    "ERA001": "# x = compute(1, 2)\n",
}


def _ruff(*args: str) -> subprocess.CalledProcessError:
    with pytest.raises(subprocess.CalledProcessError) as caught:
        subprocess.run(
            [sys.executable, "-m", "ruff", "check", "--no-cache", *args],
            capture_output=True,
            text=True,
            check=True,
        )
    return caught.value


@pytest.mark.parametrize("code", RUFF_SNIPPETS)
def test_ruff_itself_fails_each_rule(tmp_path: Path, code: str) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text(RUFF_SNIPPETS[code])
    failure = _ruff("--config", str(ROOT / "pyproject.toml"), "--select", code, str(sample))
    assert code in failure.stdout


def test_a_typed_swallow_is_caught_with_the_project_config(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text(src("try:", "    pass", "except KeyError:", "    pass"))
    failure = _ruff("--config", str(ROOT / "pyproject.toml"), "--select", "S110", str(sample))
    assert "S110" in failure.stdout


# ---- the bypasses a reviewer found; each must now fail ----

DEAD_RAISES = {
    "if False": src(
        "def f():",
        "    try:",
        "        g()",
        "    except ValueError:",
        "        if False:",
        "            raise",
        "        return 1",
    ),
    "conditional": src(
        "def f():",
        "    try:",
        "        g()",
        "    except ValueError:",
        "        if g() > 5:",
        "            raise ValueError('x') from None",
        "        return 1",
    ),
    "nested def": src(
        "def f():",
        "    try:",
        "        g()",
        "    except ValueError:",
        "        def h():",
        "            raise",
        "        return 1",
    ),
    "raise after return": src(
        "def f():",
        "    try:",
        "        g()",
        "    except ValueError:",
        "        return 1",
        "        raise",
    ),
    "empty loop": src(
        "def f():",
        "    try:",
        "        g()",
        "    except ValueError:",
        "        for _ in []:",
        "            raise",
        "        return 1",
    ),
}


@pytest.mark.parametrize("code", DEAD_RAISES.values(), ids=DEAD_RAISES.keys())
def test_a_raise_that_can_never_fire_does_not_count(tmp_path: Path, code: str) -> None:
    assert any("does not always raise" in p for p in guard.run(_with_module(tmp_path, code)))


def test_real_ways_to_fail_loudly_are_accepted(tmp_path: Path) -> None:
    code = src(
        "import sys",
        "def a():",
        "    try:",
        "        g()",
        "    except OSError as error:",
        "        if error.errno == 2:",
        "            raise SystemExit(2) from error",
        "        else:",
        "            raise",
        "def b():",
        "    try:",
        "        g()",
        "    except ValueError as error:",
        "        sys.exit('bad input')",
    )
    assert guard.run(_with_module(tmp_path, code)) == []


def test_exiting_with_success_from_a_handler_is_a_swallow(tmp_path: Path) -> None:
    code = src(
        "import sys",
        "def f():",
        "    try:",
        "        g()",
        "    except OSError:",
        "        sys.exit(0)",
    )
    assert any("does not always raise" in p for p in guard.run(_with_module(tmp_path, code)))


@pytest.mark.parametrize(
    "where", ["app/a.py", "top_level.py", "src/template_project/sub/deep/c.py"]
)
def test_handlers_anywhere_outside_scripts_are_checked(tmp_path: Path, where: str) -> None:
    repo = _copy_repo(tmp_path)
    target = repo / where
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(SWALLOWERS["handler that returns a default"])
    assert any(where in p and "does not always raise" in p for p in guard.run(repo))


def test_notebooks_are_refused(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    (repo / "analysis.ipynb").write_text("{}")
    assert any("notebooks cannot be checked" in p for p in guard.run(repo))


@pytest.mark.parametrize(
    "name", ["pyproject.toml", "ruff.toml", ".ruff.toml", "pyrightconfig.json"]
)
def test_a_nested_config_file_is_refused(tmp_path: Path, name: str) -> None:
    repo = _copy_repo(tmp_path)
    (repo / "src" / PACKAGE / name).write_text("x")
    assert any(f"src/{PACKAGE}/{name}" in p and "override" in p for p in guard.run(repo))


def test_a_type_checker_baseline_is_refused(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    (repo / ".basedpyright").mkdir()
    assert any("baseline" in p for p in guard.run(repo))


@pytest.mark.parametrize(
    "line",
    [
        f"x = 1  {NOQA.upper()}: TID251",
        "x = 1  # No" + "qa:TID251",
        "# ruff" + ": ignore[TID251]",
        "# ruff" + ": disable[TID251]",
        "# NO" + "SEC",
    ],
)
def test_suppression_comments_are_caught_in_any_case_and_form(tmp_path: Path, line: str) -> None:
    assert guard.run(_with_module(tmp_path, line + "\n")) != []


@pytest.mark.parametrize("rule", sorted(guard.REQUIRED_RULES))
def test_every_required_rule_is_enforced(tmp_path: Path, rule: str) -> None:
    repo = _copy_repo(tmp_path)
    config = repo / "pyproject.toml"
    text = config.read_text()
    assert f'"{rule}"' in text
    config.write_text(text.replace(f'"{rule}", ', "", 1).replace(f', "{rule}"', "", 1))
    assert any(rule in p for p in guard.run(repo)), rule


HIDING_CALLS = {
    "positional ignore": src("def f(b):", "    return b.decode('utf-8', 'ignore')"),
    "replace": src("def f(path):", "    return open(path, errors='replace')"),
    "non-literal check": src("import subprocess", "subprocess.run(['x'], check=0)"),
    "kwargs": src("import subprocess", "subprocess.run(['x'], **{'check': False})"),
    "simplefilter": src("import warnings", "warnings.simplefilter('ignore')"),
    "action ignore": src("import warnings", "warnings.filterwarnings(action='ignore')"),
    "gather kwargs": src(
        "import asyncio",
        "async def f(a):",
        "    await asyncio.gather(*a, **{'return_exceptions': True})",
    ),
}


@pytest.mark.parametrize("code", HIDING_CALLS.values(), ids=HIDING_CALLS.keys())
def test_more_ways_to_hide_failures_are_caught(tmp_path: Path, code: str) -> None:
    assert guard.run(_with_module(tmp_path, code)) != []


@pytest.mark.parametrize(
    ("old", "new", "expect"),
    [
        (
            'addopts = "--strict-markers"',
            'addopts = "--strict-markers --deselect tests/test_smoke.py"',
            "addopts",
        ),
        (
            "[tool.pytest.ini_options]\n",
            "[tool.pytest.ini_options]\nfilterwarnings = ['ignore']\n",
            "filterwarnings",
        ),
        ("[tool.ruff.lint]\n", "[tool.ruff.lint]\nexclude = ['src']\n", "exclude"),
        ('include = ["src", "tests", "scripts"]', 'include = ["scripts"]', "include"),
        (
            'typeCheckingMode = "standard"',
            'typeCheckingMode = "standard"\nreportGeneralTypeIssues = false',
            "reportGeneralTypeIssues",
        ),
    ],
)
def test_other_config_bypasses_are_caught(tmp_path: Path, old: str, new: str, expect: str) -> None:
    repo = _copy_repo(tmp_path)
    _edit_config(repo, old, new)
    assert any(expect in p for p in guard.run(repo)), expect


def test_exec_and_eval_are_banned_by_rule() -> None:
    assert {"S102", "S307"} <= guard.REQUIRED_RULES


EARLY_EXITS = {
    "return before raise": src(
        "def f(cache):",
        "    try:",
        "        g()",
        "    except Exception:",
        "        if cache:",
        "            return cache",
        "        raise",
    ),
    "if return else raise": src(
        "def f(x):",
        "    try:",
        "        g()",
        "    except Exception:",
        "        if x:",
        "            return 1",
        "        else:",
        "            raise",
    ),
    "break before raise": src(
        "def f(xs):",
        "    for x in xs:",
        "        try:",
        "            g(x)",
        "        except Exception:",
        "            if x:",
        "                break",
        "            raise",
    ),
    "suppressing with-block": src(
        "import contextlib",
        "def f():",
        "    try:",
        "        g()",
        "    except Exception:",
        "        with contextlib.suppress(OSError):",
        "            raise",
    ),
}


@pytest.mark.parametrize("code", EARLY_EXITS.values(), ids=EARLY_EXITS.keys())
def test_a_handler_that_can_leave_early_is_a_silent_fallback(tmp_path: Path, code: str) -> None:
    assert any("does not always raise" in p for p in guard.run(_with_module(tmp_path, code)))


@pytest.mark.parametrize(
    "call",
    [
        "sys.exit()",
        "sys.exit(0)",
        "sys.exit(code=0)",
        "sys.exit(rc)",
        "sys.exit(1 if x else 0)",
        "sys.exit(None)",
    ],
)
def test_only_a_literal_failure_exit_counts(tmp_path: Path, call: str) -> None:
    code = src(
        "import sys",
        "def f(x, rc):",
        "    try:",
        "        g()",
        "    except OSError:",
        f"        {call}",
    )
    assert any("does not always raise" in p for p in guard.run(_with_module(tmp_path, code)))


def _hide_swallower(folder: Path) -> None:
    (folder / "node_modules").mkdir(parents=True)
    (folder / "h.py").write_text(SWALLOWERS["handler that only passes"])


@pytest.mark.parametrize("git_entry", ["file", "folder"])
def test_a_nested_repository_or_worktree_is_left_to_its_own_guard(
    tmp_path: Path, git_entry: str
) -> None:
    repo = _copy_repo(tmp_path)
    before = guard.run(repo)
    worktree = repo / ".agent" / "7-task"
    _hide_swallower(worktree)
    if git_entry == "file":
        (worktree / ".git").write_text("gitdir: /elsewhere/.git/worktrees/7-task\n")
    else:
        (worktree / ".git").mkdir()
    assert guard.run(repo) == before


@pytest.mark.parametrize("where", ["src/hidden", "deep/.agent/7-task"])
def test_a_git_entry_outside_agent_hides_nothing(tmp_path: Path, where: str) -> None:
    repo = _copy_repo(tmp_path)
    (repo / ".git").mkdir()
    folder = repo / where
    _hide_swallower(folder)
    (folder / ".git").write_text("gitdir: /elsewhere\n")
    problems = guard.run(repo)
    assert any(f"{where}/h.py" in p and "does not always raise" in p for p in problems)


def test_a_worktree_name_does_not_hide_the_same_name_elsewhere(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    (repo / ".agent" / "hidden" / ".git").mkdir(parents=True)
    _hide_swallower(repo / "src" / "hidden")
    problems = guard.run(repo)
    assert any("src/hidden/h.py" in p and "does not always raise" in p for p in problems)


def test_a_git_entry_deeper_inside_agent_hides_nothing(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    folder = repo / ".agent" / "7-task" / "sub"
    _hide_swallower(folder)
    (folder / ".git").mkdir()
    problems = guard.run(repo)
    assert any(".agent/7-task/sub/h.py" in p and "does not always raise" in p for p in problems)


def test_code_under_agent_without_its_own_git_is_still_checked(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    _hide_swallower(repo / ".agent" / "7-task")
    problems = guard.run(repo)
    assert any(".agent/7-task/h.py" in p and "does not always raise" in p for p in problems)
    assert any("node_modules hides code" in p for p in problems)


def test_code_hidden_in_a_node_modules_folder_is_still_checked(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    hidden = repo / "src" / PACKAGE / "node_modules"
    hidden.mkdir()
    (hidden / "h.py").write_text(SWALLOWERS["handler that only passes"])
    problems = guard.run(repo)
    assert any("node_modules/h.py" in p and "does not always raise" in p for p in problems)
    assert any("node_modules hides code" in p for p in problems)


@pytest.mark.parametrize(
    "name", ["pytest.ini", ".pytest.ini", "tox.ini", "setup.cfg", "pytest.toml"]
)
def test_other_pytest_config_files_are_refused(tmp_path: Path, name: str) -> None:
    repo = _copy_repo(tmp_path)
    (repo / name).write_text("[pytest]\naddopts = --deselect tests/test_guard.py\n")
    assert any(name in p and "override" in p for p in guard.run(repo))


def test_a_conftest_hook_that_could_change_results_is_refused(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    (repo / "conftest.py").write_text(
        src("def pytest_sessionfinish(session, exitstatus):", "    session.exitstatus = 0")
    )
    assert any("pytest hook" in p for p in guard.run(repo))


def test_a_conftest_with_only_fixtures_is_fine(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    (repo / "conftest.py").write_text(
        src("import pytest", "@pytest.fixture", "def thing():", "    return 1")
    )
    assert guard.run(repo) == []


@pytest.mark.parametrize(
    ("old", "new", "expect"),
    [
        (
            "[tool.pytest.ini_options]\n",
            "[tool.pytest.ini_options]\npython_functions = ['only_this']\n",
            "python_functions",
        ),
        (
            "[tool.pytest.ini_options]\n",
            "[tool.pytest.ini_options]\nnorecursedirs = ['tests']\n",
            "norecursedirs",
        ),
        (
            'typeCheckingMode = "standard"',
            'typeCheckingMode = "standard"\nanalyzeUnannotatedFunctions = false',
            "analyzeUnannotatedFunctions",
        ),
        (
            'typeCheckingMode = "standard"',
            'typeCheckingMode = "standard"\nreportGeneralTypeIssues = "warning"',
            "reportGeneralTypeIssues",
        ),
        (
            "[tool.ruff.lint]\n",
            "[tool.ruff.format]\nexclude = ['src']\n[tool.ruff.lint]\n",
            "format",
        ),
    ],
)
def test_unknown_settings_are_refused_rather_than_trusted(
    tmp_path: Path, old: str, new: str, expect: str
) -> None:
    repo = _copy_repo(tmp_path)
    _edit_config(repo, old, new)
    assert any(expect in p for p in guard.run(repo)), expect


@pytest.mark.parametrize(
    "line",
    [
        "raise ValueError('x')  # no" + "qa: B904",
        "subprocess.run(['a'])  # no" + "qa: PLW1510",
        "eval('1')  # no" + "qa: S307",
        "x = 1  # no" + "qa: RUF100",
    ],
)
def test_every_required_rule_code_is_protected_from_noqa(tmp_path: Path, line: str) -> None:
    assert any("noqa" in p for p in guard.run(_with_module(tmp_path, line + "\n")))
