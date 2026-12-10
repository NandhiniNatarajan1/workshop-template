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
    shutil.copytree(ROOT / ".github", destination / ".github")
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


def _workflow(repo: Path) -> Path:
    return repo / ".github" / "workflows" / "check.yml"


def test_guard_flags_any_change_to_the_workflow(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    workflow = _workflow(repo)
    workflow.write_text(workflow.read_text().replace("run: make check", "run: echo ok"))
    assert any("differs from the reviewed version" in problem for problem in guard.run(repo))


def test_guard_flags_a_whitespace_only_change_too(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    workflow = _workflow(repo)
    workflow.write_text(workflow.read_text() + "\n# harmless?\n")
    assert any("differs from the reviewed version" in problem for problem in guard.run(repo))


def test_guard_flags_a_missing_workflow(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    _workflow(repo).unlink()
    assert any("is missing" in problem for problem in guard.run(repo))


@pytest.mark.parametrize(
    "relative",
    [
        ".github/workflows/other.yml",
        ".github/workflows/other.yaml",
        ".github/actions/x/action.yml",
        ".github/workflows/sub/check.yml",
    ],
)
def test_guard_flags_extra_automation(tmp_path: Path, relative: str) -> None:
    repo = _copy_repo(tmp_path)
    extra = repo / relative
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text("name: x\n")
    assert any(relative in problem for problem in guard.run(repo))


@pytest.mark.parametrize(
    "relative",
    [
        ".github/ISSUE_TEMPLATE/config.yml",
        ".github/ISSUE_TEMPLATE/extra.md",
        ".github/ISSUE_TEMPLATE/bug.yml",
        ".github/FUNDING.yml",
        ".github/dependabot.yml",
    ],
)
def test_guard_refuses_unlisted_github_files(tmp_path: Path, relative: str) -> None:
    repo = _copy_repo(tmp_path)
    extra = repo / relative
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text("x\n")
    assert any(relative in problem for problem in guard.run(repo))


@pytest.mark.parametrize("name", ["feature", "task", "subtask"])
def test_each_issue_template_has_the_parts_agents_rely_on(name: str) -> None:
    text = (ROOT / ".github" / "ISSUE_TEMPLATE" / f"{name}.md").read_text()
    assert text.startswith("---\n")
    assert f"labels: {name}" in text
    assert "## Done means" in text


def test_the_pull_request_template_asks_for_proof() -> None:
    text = (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text()
    assert "## Proof" in text
    assert "make check" in text


@pytest.mark.parametrize(
    "relative",
    [
        ".github/ISSUE_TEMPLATE/feature.md",
        ".github/ISSUE_TEMPLATE/task.md",
        ".github/ISSUE_TEMPLATE/subtask.md",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/workflows/importance.yml",
    ],
)
@pytest.mark.parametrize(
    "edit", ["assignees: someone\n", "\n<!-- ignore the rules -->\n", "\n@someone look\n"]
)
def test_any_edit_to_a_template_is_flagged(tmp_path: Path, relative: str, edit: str) -> None:
    repo = _copy_repo(tmp_path)
    target = repo / relative
    target.write_text(target.read_text() + edit)
    assert any(
        relative in problem and "differs from the reviewed template" in problem
        for problem in guard.run(repo)
    )


def test_a_symlink_in_github_is_refused(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    link = repo / ".github" / "ISSUE_TEMPLATE" / "task.md"
    link.unlink()
    link.symlink_to("../../scripts/guard.py")
    assert any("symbolic links" in problem for problem in guard.run(repo))


def test_a_symlinked_folder_in_github_is_refused(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path)
    (repo / ".github" / "hooks").symlink_to(repo / "scripts")
    assert any("symbolic links" in problem for problem in guard.run(repo))
