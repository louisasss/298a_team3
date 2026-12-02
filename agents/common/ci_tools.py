"""Read-only tools for the CI-stage agent: what a PR changed, and how its tests went."""
import subprocess

MAX_DIFF_CHARS = 8000  # about 2,000 tokens; the ci_pr budget is 12,000 tokens per decision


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