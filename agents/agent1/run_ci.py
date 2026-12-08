"""Run the CI-stage agent on a pull request or release: review its diff and test results, write the verdict and a PR comment."""
import argparse
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent.parent / "common"))
from agent import make_client, run_agent  # noqa: E402
from ci_tools import CI_TOOL_DEFINITIONS, commit_log, git_diff, make_ci_tools  # noqa: E402
from config import load_config  # noqa: E402
from validate import build_fallback  # noqa: E402

MARKER = "<!-- agent1-ci-review -->"  # hidden tag so the workflow can find and update its own comment


def _block_style(dumper, text):
    """Write multi-line strings as readable YAML blocks (|) instead of one escaped line."""
    style = "|" if "\n" in text else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


yaml.add_representer(str, _block_style, Dumper=yaml.SafeDumper)


def test_line(tests):
    """One line summarizing the test report, written by the code, not the model."""
    if not tests or not tests.get("available", True):
        return "**Tests:** no test report\n\n"
    passed = tests["tests"] - tests["failed"] - tests["errors"] - tests["skipped"]
    return f"**Tests:** {passed} passed, {tests['failed']} failed, {tests['errors']} errors, {tests['skipped']} skipped\n\n"


def format_comment(output, tests=None):
    """The PR comment for one ci_output verdict, in Markdown."""
    if output["fallback_used"]:
        return (
            f"{MARKER}\n"
            "### Agent review: unavailable\n"
            f"The agent could not review this PR ({output['fallback_reason']}). "
            "There is no agent input; review as usual.\n\n"
            f"{test_line(tests)}"
        )
    endpoints = ", ".join(f"`{e}`" for e in output["endpoints_touched"]) or "none"
    return (
        f"{MARKER}\n"
        "### Agent review (advisory, does not block merging)\n"
        f"**Risk:** {output['risk_level']}\n\n"
        f"{test_line(tests)}"
        f"**Endpoints touched:** {endpoints}\n\n"
        f"**Watch after merging:** {output.get('watch', '')}\n"
    )


def add_release_facts(brief, input_data, config, repo="."):
    """Replace the fields that git and the config know for certain: the SHAs, whether the brief is partial, and the model's name."""
    base, head = input_data["base_sha"], input_data["head_sha"]
    log = commit_log(base, head, repo)
    brief["last_deployed_sha"] = base
    brief["release_sha"] = head
    brief["commit_shas"] = [c["sha"] for c in log["commits"]]
    brief["partial_brief"] = git_diff(base, head, repo)["truncated"] or log["more_commits"] > 0
    brief["llm_name"] = config["model"]["name"]
    return brief


def brief_configmap(brief):
    """The release brief as a Kubernetes ConfigMap for the overlay; readable with kubectl get configmap release-brief -o yaml."""
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "release-brief"},
        "data": {
            "brief.json": json.dumps(brief, indent=2),
            "risk_level": brief["risk_level"],
            "release_sha": brief["release_sha"],
            "fallback_used": str(brief["fallback_used"]).lower(), # "true" or "false"
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["pr", "release"], default="pr", help="review a pull request, or brief a release")
    parser.add_argument("--base", required=True, help="the PR's base SHA, or the last deployed SHA")
    parser.add_argument("--head", required=True, help="the PR's head SHA, or the release SHA")
    parser.add_argument("--test-results", help="pr mode: path to the JUnit XML test report (may not exist if tests crashed)")
    parser.add_argument("--pr-number", type=int, help="pr mode: the pull request number")
    parser.add_argument("--out", default="verdict.json", help="where to write the JSON verdict or brief")
    parser.add_argument("--comment", default="comment.md", help="pr mode: where to write the PR comment")
    parser.add_argument("--configmap", help="release mode: where to write the brief as a Kubernetes ConfigMap (YAML)")
    parser.add_argument("--log", help="decision log (JSON Lines); not written if omitted")
    args = parser.parse_args()

    # set up input for current mode
    if args.mode == "pr":
        if args.test_results is None or args.pr_number is None:
            parser.error("--test-results and --pr-number are required in pr mode")
        agent_mode = "ci_pr"
        input_data = {
            "ci_agent_produces": "ci_output",
            "base_sha": args.base,
            "head_sha": args.head,
            "pr_number": args.pr_number,
            "test_results_path": args.test_results,
        }
    else:
        agent_mode = "ci_release"
        input_data = {"ci_agent_produces": "release_brief", "base_sha": args.base, "head_sha": args.head}

    tools = make_ci_tools(input_data)
    definitions = [d for d in CI_TOOL_DEFINITIONS if d["name"] in tools]  # only the tools for this mode

    # run the agent or fall back if agent can't run
    config = load_config()
    try:
        client = make_client(config, agent_mode)
    except ValueError as error:
        print(f"Agent unavailable: {error}")
        output = build_fallback(agent_mode, "model_error", input_data=input_data)
    else:
        output, _ = run_agent(agent_mode, input_data, client, config, tools, definitions, log_path=args.log)

    if args.mode == "release" and not output["fallback_used"]:
        output = add_release_facts(output, input_data, config)

    # write results
    Path(args.out).write_text(json.dumps(output, indent=2))
    if args.mode == "pr":
        try:
            tests = tools["test_results"]()
        except Exception:  # noqa: BLE001 - a broken report must not stop the comment
            tests = None
        Path(args.comment).write_text(format_comment(output, tests))
    if args.mode == "release" and args.configmap:
        Path(args.configmap).write_text(yaml.safe_dump(brief_configmap(output), sort_keys=False))
    print(f"{agent_mode}: risk {output['risk_level']}, fallback {output['fallback_used']}")


if __name__ == "__main__":
    main()
