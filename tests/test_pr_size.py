"""Tests for scripts/pr_size.py on throwaway git repos."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "pr_size.py"


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "1+t@users.noreply.github.com")
    git(tmp_path, "config", "user.name", "t")
    (tmp_path / "base.txt").write_text("base\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "switch", "-q", "-c", "work")
    return tmp_path


def commit(repo: Path, name: str, content: bytes | str, message: str = "work") -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)


def _command(repo: Path, base: str = "main") -> list[str]:
    return [sys.executable, str(SCRIPT), base]


def passes(repo: Path) -> bool:
    subprocess.run(_command(repo), cwd=repo, capture_output=True, text=True, check=True)
    return True


def fails(repo: Path, base: str = "main") -> int:
    with pytest.raises(subprocess.CalledProcessError) as caught:
        subprocess.run(_command(repo, base), cwd=repo, capture_output=True, text=True, check=True)
    return caught.value.returncode


def lines(count: int) -> str:
    return "".join(f"l{i}\n" for i in range(count))


def test_a_small_pr_passes(repo: Path) -> None:
    commit(repo, "a.txt", lines(100))
    assert passes(repo)


def test_exactly_at_the_cap_passes_and_one_over_fails(repo: Path) -> None:
    commit(repo, "a.txt", lines(400))
    assert passes(repo)
    commit(repo, "b.txt", "x\n")
    assert fails(repo) == 1


def test_the_whole_pr_counts_not_each_commit(repo: Path) -> None:
    for i in range(5):
        commit(repo, f"f{i}.txt", lines(100), message=f"part {i}")
    assert fails(repo) == 1


def test_deleted_lines_count_too(repo: Path) -> None:
    commit(repo, "big.txt", lines(300))
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", "--ff-only", "work")
    git(repo, "switch", "-q", "-c", "cleanup")
    commit(repo, "big.txt", lines(0))
    commit(repo, "new.txt", lines(150))
    assert fails(repo) == 1


def test_only_the_lock_file_is_excluded(repo: Path) -> None:
    commit(repo, "uv.lock", lines(5000))
    assert passes(repo)
    commit(repo, "other.lock", lines(500))
    assert fails(repo) == 1


def test_a_binary_file_counts_as_the_whole_cap(repo: Path) -> None:
    commit(repo, "image.bin", b"\x00\x01\x02" * 100)
    commit(repo, "small.txt", "x\n")
    assert fails(repo) == 1


def test_a_huge_single_line_hits_the_byte_cap(repo: Path) -> None:
    commit(repo, "minified.json", "x" * 60_000)
    assert fails(repo) == 1


def test_a_rename_is_counted_as_a_delete_and_an_add(repo: Path) -> None:
    commit(repo, "old.txt", lines(250))
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", "--ff-only", "work")
    git(repo, "switch", "-q", "-c", "rename")
    git(repo, "mv", "old.txt", "new.txt")
    git(repo, "commit", "-qm", "rename")
    assert fails(repo) == 1


def test_a_pr_cannot_exempt_itself(repo: Path) -> None:
    commit(repo, "a.txt", lines(500))
    commit(repo, ".size-exempt", "please\n")
    assert fails(repo) == 1


def test_an_exemption_that_already_exists_on_the_base_is_honoured(repo: Path) -> None:
    git(repo, "switch", "-q", "main")
    commit(repo, ".size-exempt", "scaffolding\n", message="exempt")
    git(repo, "switch", "-q", "-c", "big")
    commit(repo, "a.txt", lines(500))
    assert passes(repo)


def test_a_missing_base_fails_loudly(repo: Path) -> None:
    assert fails(repo, "no-such-ref") != 0


def test_one_big_binary_file_fails(repo: Path) -> None:
    commit(repo, "blob.bin", b"\x00\x01\x02\x03" * 200_000)
    assert fails(repo) == 1


def test_a_readable_script_with_a_nul_byte_is_still_counted_as_code(repo: Path) -> None:
    payload = b"#\x00\n" + b"".join(b"x=%d\n" % i for i in range(5000))
    commit(repo, "payload.py", payload)
    assert fails(repo) == 1


def test_marking_a_file_as_not_diffable_does_not_hide_it(repo: Path) -> None:
    commit(repo, ".gitattributes", "big.txt -diff\nbig.txt binary\n")
    commit(repo, "big.txt", lines(3000))
    assert fails(repo) == 1


def test_a_nested_lock_file_is_not_excluded(repo: Path) -> None:
    commit(repo, "sub/uv.lock", lines(2000))
    assert fails(repo) == 1


@pytest.mark.parametrize("kind", ["directory", "symlink"])
def test_only_a_real_file_counts_as_an_exemption(repo: Path, kind: str) -> None:
    git(repo, "switch", "-q", "main")
    if kind == "directory":
        commit(repo, ".size-exempt/readme.txt", "x\n", message="fake exempt")
    else:
        (repo / ".size-exempt").symlink_to("base.txt")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "fake exempt")
    git(repo, "switch", "-q", "-c", "big")
    commit(repo, "a.txt", lines(500))
    assert fails(repo) == 1


def test_a_non_utf8_file_is_counted_not_a_crash(repo: Path) -> None:
    commit(repo, "latin.py", "caf\xe9 = 1\n".encode("latin-1") * 100)
    assert passes(repo)
    commit(repo, "more.py", lines(400))
    assert fails(repo) == 1


def test_file_names_with_tabs_and_quotes_are_counted(repo: Path) -> None:
    commit(repo, 'we"ird\tname.txt', lines(450))
    assert fails(repo) == 1


def test_merging_the_base_into_the_branch_does_not_shrink_the_count(repo: Path) -> None:
    commit(repo, "mine.txt", lines(450))
    git(repo, "switch", "-q", "main")
    commit(repo, "other.txt", lines(9000), message="main moves on")
    git(repo, "switch", "-q", "work")
    git(repo, "merge", "-q", "--no-edit", "main")
    assert fails(repo) == 1
