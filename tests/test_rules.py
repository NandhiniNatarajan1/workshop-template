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
    assert any("does not raise" in problem for problem in problems)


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


def test_an_allowlisted_handler_is_accepted(tmp_path: Path) -> None:
    repo = _with_module(tmp_path, SWALLOWERS["handler that only passes"])
    (repo / "scripts" / "fallback_allowlist.txt").write_text(f"src/{PACKAGE}/bad.py::f\n")
    assert guard.run(repo) == []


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
