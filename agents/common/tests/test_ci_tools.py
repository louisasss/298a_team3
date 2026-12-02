import subprocess

import pytest
from ci_tools import MAX_DIFF_CHARS, git_diff


def git(repo, *args):
    """Run a git command in the test repo and return its output."""
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def make_repo(tmp_path, files):
    """A repo with one empty first commit and a second commit adding `files`; returns (repo, base_sha, head_sha)."""
    git(tmp_path, "init", "-q")
    git(tmp_path, "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-q", "--allow-empty", "-m", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    for name, content in files.items():
        (tmp_path / name).write_text(content)
    git(tmp_path, "add", ".")
    git(tmp_path, "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-q", "-m", "change")
    head = git(tmp_path, "rev-parse", "HEAD")
    return tmp_path, base, head


# A small change: the changed file is listed, and nothing is cut off.
def test_git_diff_lists_changed_files(tmp_path):
    repo, base, head = make_repo(tmp_path, {"app.py": "print('hi')\n"})
    result = git_diff(base, head, repo=str(repo))
    assert result["files_changed"] == ["app.py"]
    assert result["truncated"] is False


# The diff text contains the actual change, so the agent can read what was added.
def test_git_diff_includes_the_change(tmp_path):
    repo, base, head = make_repo(tmp_path, {"app.py": "print('hi')\n"})
    result = git_diff(base,head,repo=(str(repo)))
    assert "print('hi')" in result["diff"]


# Every changed file is listed, even when there are several.
def test_git_diff_lists_every_file(tmp_path):
    repo, base, head = make_repo(tmp_path, {"app.py": "print('hi')\n", "README.md": "x\n"})
    result = git_diff(base, head, repo=str(repo))
    assert sorted(result["files_changed"]) == ["README.md", "app.py"] #capital letters sorted alphabetically before lowercase


# A diff over the limit is cut to exactly MAX_DIFF_CHARS and flagged, so it can't blow the token budget.
def test_git_diff_truncates_long_diffs(tmp_path):
    repo, base, head = make_repo(tmp_path, {"big.txt": "x" * (MAX_DIFF_CHARS + 100)})
    result = git_diff(base, head, repo=str(repo))
    assert result["truncated"] is True
    assert len(result["diff"]) == MAX_DIFF_CHARS


# An unknown commit raises an error, which the agent loop turns into a tool_error fallback.
def test_git_diff_unknown_sha_raises(tmp_path):
    repo, base, head = make_repo(tmp_path, {"app.py": "print('hi')\n"})
    with pytest.raises(subprocess.CalledProcessError):
        git_diff("0" * 40, head, repo=str(repo))