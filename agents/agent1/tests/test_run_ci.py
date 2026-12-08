import json
import subprocess

import yaml
from run_ci import MARKER, add_release_facts, brief_configmap, format_comment

VERDICT = {
    "risk_level": "medium",
    "endpoints_touched": ["/shipments", "/shipments/{shipment_id}"],
    "watch": "Error rate on POST /shipments after deploy.",
    "fallback_used": False,
}
FALLBACK = {"risk_level": "unknown", "endpoints_touched": [], "fallback_used": True, "fallback_reason": "timeout"}
CONFIG = {"model": {"name": "test-model"}}
WRONG = {"risk_level": "low", "endpoints_touched": [], "watch": "x", "last_deployed_sha": "a" * 40,
         "release_sha": "b" * 40, "commit_shas": ["c" * 40], "partial_brief": True, "llm_name": "unknown",
         "fallback_used": False}


#helper
def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


#helper
def commit(repo, name, content, message):
    """Write one file and commit it; returns the new SHA."""
    (repo / name).write_text(content)
    git(repo, "add", ".")
    git(repo, "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


# A normal verdict shows the risk, every endpoint and what to watch.
def test_comment_shows_verdict():
    comment = format_comment(VERDICT)
    assert "medium" in comment
    assert "`/shipments`" in comment
    assert "Error rate on POST /shipments after deploy." in comment


# A fallback says the agent was unavailable, and why, so reviewers don't wait for it.
def test_comment_shows_fallback():
    comment = format_comment(FALLBACK)
    assert "unavailable" in comment 
    assert "timeout" in comment


# No endpoints: says "none" instead of leaving a blank.
def test_comment_without_endpoints():
    comment = format_comment({**VERDICT, "endpoints_touched": []})
    assert "**Endpoints touched:** none" in comment


# Every comment starts with the hidden marker, so the workflow can find and update it.
def test_comment_starts_with_marker():
    assert format_comment(VERDICT).startswith(MARKER)
    assert format_comment(FALLBACK).startswith(MARKER)


# The model's guesses for SHAs, partial_brief and llm_name are replaced by the facts from git and the config.
def test_release_facts_replace_model_guesses(tmp_path):
    git(tmp_path, "init", "-q")
    base = commit(tmp_path, "app.py", "v1\n", "first")
    head = commit(tmp_path, "app.py", "v2\n", "second")
    brief = add_release_facts(dict(WRONG), {"base_sha": base, "head_sha": head}, CONFIG, repo=str(tmp_path))
    assert brief["last_deployed_sha"] == base
    assert brief["release_sha"] == head
    assert brief["commit_shas"] == [head]
    assert brief["partial_brief"] is False
    assert brief["llm_name"] == "test-model"


# The model's judgment (risk, endpoints, watch) is kept as it is.
def test_release_facts_keep_judgment(tmp_path):
    git(tmp_path, "init", "-q")
    base = commit(tmp_path, "app.py", "v1\n", "first")
    head = commit(tmp_path, "app.py", "v2\n", "second")
    brief = add_release_facts(dict(WRONG), {"base_sha": base, "head_sha": head}, CONFIG, repo=str(tmp_path))
    assert brief["risk_level"] == "low"
    assert brief["watch"] == "x"


# The ConfigMap is valid Kubernetes YAML: every data value is a string, and the full brief can be read back.
def test_brief_configmap(tmp_path):
    configmap = yaml.safe_load(yaml.safe_dump(brief_configmap(WRONG)))
    assert configmap["kind"] == "ConfigMap"
    assert all(isinstance(value, str) for value in configmap["data"].values())
    assert json.loads(configmap["data"]["brief.json"]) == WRONG
    assert configmap["data"]["fallback_used"] == "false"

    
# The comment shows the test counts from the report, computed by the code.
def test_comment_shows_test_counts():
    tests = {"tests": 35, "failed": 1, "errors": 0, "skipped": 2}
    assert "**Tests:** 32 passed, 1 failed, 0 errors, 2 skipped" in format_comment(VERDICT, tests)


# Without a report, the comment says so, in both the verdict and the fallback version.
def test_comment_without_test_report():
    assert "**Tests:** no test report" in format_comment(VERDICT, {"available": False})
    assert "**Tests:** no test report" in format_comment(FALLBACK)
    
