import shutil
from pathlib import Path

import pytest

import guard

ROOT = Path(__file__).resolve().parents[1]


def _copy_repo(destination: Path) -> Path:
    for name in ("Makefile", "pyproject.toml"):
        shutil.copy(ROOT / name, destination / name)
    for folder in ("src", "tests", "scripts"):
        shutil.copytree(
            ROOT / folder, destination / folder, ignore=shutil.ignore_patterns("__pycache__")
        )
    return destination


def test_guard_passes_on_this_repo() -> None:
    assert guard.run(ROOT) == []


def test_guard_flags_a_dropped_check_step(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    makefile = repo / "Makefile"
    makefile.write_text(
        makefile.read_text().replace("check: guard fmt-check lint types test", "check: lint")
    )
    assert any("no longer runs" in problem for problem in guard.run(repo))


def test_guard_flags_a_swallowed_failure(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    makefile = repo / "Makefile"
    makefile.write_text(
        makefile.read_text().replace("\t$(UV) run --locked pytest", "\t-$(UV) run --locked pytest")
    )
    assert any("ignores failures" in problem for problem in guard.run(repo))


def test_guard_flags_lenient_type_checking(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    config = repo / "pyproject.toml"
    config.write_text(
        config.read_text().replace('typeCheckingMode = "standard"', 'typeCheckingMode = "off"')
    )
    assert any("typeCheckingMode" in problem for problem in guard.run(repo))


@pytest.mark.parametrize(
    "line",
    [
        "assert " + "True",
        "@pytest.mark." + "skip",
        "# pyright: " + "basic",
        "# ruff: " + "noqa",
        "# fmt: " + "off",
    ],
)
def test_guard_flags_hollow_test_tricks(tmp_path: Path, line: str) -> None:
    repo = _copy_repo(tmp_path)
    (repo / "tests" / "test_extra.py").write_text(f"{line}\n")
    assert any("test_extra.py" in problem for problem in guard.run(repo))
