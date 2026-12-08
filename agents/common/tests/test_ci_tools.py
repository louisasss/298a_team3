import subprocess

import pytest
from ci_tools import (
    CI_TOOL_DEFINITIONS,
    MAX_COMMITS,
    MAX_DIFF_CHARS,
    MAX_FAILURES,
    commit_log,
    git_diff,
    make_ci_tools,
    read_test_results,
)


#helper
def git(repo, *args):
    """Run a git command in the test repo and return its output."""
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


#helper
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


#helper
def add_commit(repo, name, content, message):
    """Add one more commit to a test repo; returns its SHA."""
    (repo / name).write_text(content)
    git(repo, "add", ".")
    git(repo, "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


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


def write_report(tmp_path, cases):
    """A JUnit XML report with the given <testcase> elements; returns its path."""
    path = tmp_path / "report.xml"
    path.write_text(f'<testsuites><testsuite name="pytest">{"".join(cases)}</testsuite></testsuites>')
    return path


PASSED = '<testcase classname="tests.test_app" name="test_ok"/>'
FAILED = '<testcase classname="tests.test_app" name="test_bad"><failure message="assert 404 == 200">traceback</failure></testcase>'
ERRORED = '<testcase classname="tests.test_app" name="test_broken"><error message="fixture failed">traceback</error></testcase>'
SKIPPED = '<testcase classname="tests.test_app" name="test_later"><skipped message="not ready"/></testcase>'


# Each kind of result is counted under its own key.
def test_read_test_results_counts(tmp_path):
    result = read_test_results(write_report(tmp_path, [PASSED, FAILED, ERRORED, SKIPPED]))
    assert result["tests"] == 4
    assert result["failed"] == 1
    assert result["errors"] == 1
    assert result["skipped"] == 1


# A failed test is listed by name with its message, not the traceback.
def test_read_test_results_lists_failure(tmp_path):
    result = read_test_results(write_report(tmp_path, [PASSED, FAILED]))
    assert result["failures"] == [{"test": "tests.test_app::test_bad", "message": "assert 404 == 200"}]


# A clean run has no failures listed.
def test_read_test_results_all_passed(tmp_path):
    result = read_test_results(write_report(tmp_path, [PASSED, PASSED]))
    assert result["failures"] == []
    assert result["more_failures"] == 0


# Only MAX_FAILURES are listed; the rest are counted, so the agent knows how many it didn't see.
def test_read_test_results_caps_failures(tmp_path):
    result = read_test_results(write_report(tmp_path, [FAILED] * (MAX_FAILURES + 3)))
    assert len(result["failures"]) == MAX_FAILURES
    assert result["more_failures"] == 3


# The model sees exactly the tools that exist: every definition has a function, and every function a definition.
def test_ci_tool_names_match_definitions():
    pr_tools = make_ci_tools({"base_sha": "a" * 40, "head_sha": "b" * 40})
    release_tools = make_ci_tools({"ci_agent_produces": "release_brief", "base_sha": "a" * 40, "head_sha": "b" * 40})
    assert sorted({*pr_tools, *release_tools}) == sorted(d["name"] for d in CI_TOOL_DEFINITIONS)


# git_diff is bound to the input's SHAs, so the model needs no arguments.
def test_ci_git_diff_uses_input_shas(tmp_path):
    repo, base, head = make_repo(tmp_path, {"app.py": "print('hi')\n"})
    tools = make_ci_tools({"base_sha": base, "head_sha": head}, repo=str(repo))
    assert tools["git_diff"]()["files_changed"] == ["app.py"]


# No report path in the input: the agent is told, instead of the review failing.
def test_ci_test_results_without_path():
    tools = make_ci_tools({"base_sha": "a" * 40, "head_sha": "b" * 40})
    assert tools["test_results"]()["available"] is False

# A path to a report that doesn't exist (e.g. the tests crashed first): same as no report.
def test_ci_test_results_missing_file(tmp_path):
    tools = make_ci_tools({"base_sha": "a" * 40, "head_sha": "b" * 40, "test_results_path": str(tmp_path / "missing.xml")})
    assert tools["test_results"]()["available"] is False


# A real report is read and summarized.
def test_ci_test_results_reads_report(tmp_path):
    path = write_report(tmp_path, [PASSED, FAILED])
    tools = make_ci_tools({"base_sha": "a" * 40, "head_sha": "b" * 40, "test_results_path": str(path)})
    assert tools["test_results"]()["failed"] == 1


# Each commit since the base is listed with its full SHA and subject, newest first.
def test_commit_log_lists_commits(tmp_path):
    repo, base, first = make_repo(tmp_path, {"app.py": "v1\n"}) # "change" commit
    second = add_commit(repo, "app.py", "v2\n", "Fix the status route")
    result = commit_log(base, second, repo=str(repo))
    assert [c["sha"] for c in result["commits"]] == [second, first]
    assert result["commits"][0]["subject"] == "Fix the status route"


# Only commits after the base count: the base itself is not part of the release.
def test_commit_log_excludes_base(tmp_path):
    repo, base, head = make_repo(tmp_path, {"app.py": "v1\n"})
    result = commit_log(base, head, repo=str(repo))
    assert len(result["commits"]) == 1


# At most MAX_COMMITS are listed; the rest are counted.
def test_commit_log_caps_commits(tmp_path):
    repo, base, head = make_repo(tmp_path, {"app.py": "v0\n"})
    for i in range(MAX_COMMITS + 2):
        head = add_commit(repo, "app.py", f"v{i + 1}\n", f"change {i}")
    result = commit_log(base, head, repo=str(repo))
    assert len(result["commits"]) == MAX_COMMITS
    assert result["more_commits"] == 3


# A release brief gets the commit log instead of a test report (the release input has no report).
def test_ci_tools_per_mode():
    pr_tools = make_ci_tools({"base_sha": "a" * 40, "head_sha": "b" * 40})
    release_tools = make_ci_tools({"ci_agent_produces": "release_brief", "base_sha": "a" * 40, "head_sha": "b" * 40})
    assert sorted(pr_tools) == ["git_diff", "test_results"]
    assert sorted(release_tools) == ["commit_log", "git_diff"]
