"""Read-only tools for the CI-stage agent: what a PR or release changed, and how its tests went."""
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

MAX_COMMITS = 10 # the release_brief schema allows at most 10 commit_shas
MAX_DIFF_CHARS = 8000  # about 2,000 tokens; the ci_pr budget is 12,000 tokens per decision
MAX_FAILURES = 10  # list at most 10 failed tests; a PR that breaks 200 tests shouldn't flood the agent
MAX_MESSAGE_CHARS = 300  # first line of the assertion message, not the whole traceback


def git_diff(base_sha, head_sha, repo="."):
    """Files changed between two commits, and the diff itself, cut to MAX_DIFF_CHARS."""
    files = subprocess.run(
        ["git", "-C", repo, "diff", "--name-only", base_sha, head_sha],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    diff = subprocess.run(
        ["git", "-C", repo, "diff", base_sha, head_sha],
        capture_output=True, text=True, check=True,
    ).stdout
    return {
        "files_changed": files,
        "diff": diff[:MAX_DIFF_CHARS],
        "truncated": len(diff) > MAX_DIFF_CHARS,
    }


def read_test_results(path):
    """Counts from a JUnit XML test report, plus the name and message of each failed test (at most MAX_FAILURES)."""
    root = ET.parse(path).getroot()
    counts = {"tests": 0, "failed": 0, "errors": 0, "skipped": 0}
    failures = []
    for case in root.iter("testcase"):
        counts["tests"] += 1
        failure = case.find("failure")
        error = case.find("error")
        if case.find("skipped") is not None:
            counts["skipped"] += 1
        elif failure is not None:
            counts["failed"] += 1
            failures.append({
                "test": f"{case.get('classname')}::{case.get('name')}",
                "message": (failure.get("message") or "")[:MAX_MESSAGE_CHARS],
            })
        elif error is not None:
            counts["errors"] += 1
            failures.append({
                "test": f"{case.get('classname')}::{case.get('name')}",
                "message": (error.get("message") or "")[:MAX_MESSAGE_CHARS],
            })
    return {
        **counts,
        "failures": failures[:MAX_FAILURES],
        "more_failures": max(0, len(failures) - MAX_FAILURES),
    }


def commit_log(base_sha, head_sha, repo="."):
    """The commits between two SHAs, newest first: full SHA and subject line, at most MAX_COMMITS."""
    lines = subprocess.run(
        ["git", "-C", repo, "log", "--format=%H %s", f"{base_sha}..{head_sha}"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    commits = [{"sha": line[:40], "subject": line[41:]} for line in lines]
    return {
        "commits": commits[:MAX_COMMITS],
        "more_commits": max(0, len(commits) - MAX_COMMITS),
    }


def make_ci_tools(input_data, repo="."):
    """The CI tools, bound to one ci_input: the model calls them without arguments."""

    def git_diff_tool():
        return git_diff(input_data["base_sha"], input_data["head_sha"], repo)

    def test_results_tool():
        path = input_data.get("test_results_path")
        if path is None or not Path(path).exists():
            return {"available": False, "reason": "no test report for this run"}
        return read_test_results(path)

    def commit_log_tool():
        return commit_log(input_data["base_sha"], input_data["head_sha"], repo)

    if input_data.get("ci_agent_produces") == "release_brief":
        return {"git_diff": git_diff_tool, "commit_log": commit_log_tool}
    return {"git_diff": git_diff_tool, "test_results": test_results_tool}


CI_TOOL_DEFINITIONS = [
    {
        "name": "git_diff",
        "description": (
            "The files changed in this pull request or release, and the diff itself (cut off after "
            f"{MAX_DIFF_CHARS} characters; truncated is true if so)."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "test_results",
        "description": (
            "Returns the test counts, the failed tests' names and messages (cut off after "
            f"{MAX_FAILURES} failures, more_failures counts the rest); it returns available: false when there's no report."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "commit_log",
        "description": (
            "Returns the commits in this release, newest first; each commit is returned with its full SHA and subject line (cut off after "
            f"{MAX_COMMITS} commits, more_commits counts the rest)."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]
