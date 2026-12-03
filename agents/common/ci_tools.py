"""Read-only tools for the CI-stage agent: what a PR changed, and how its tests went."""
import subprocess
import xml.etree.ElementTree as ET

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