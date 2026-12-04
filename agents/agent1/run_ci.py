"""Run the CI-stage agent on a pull request: review its diff and test results, write the verdict and a PR comment."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "common"))
from agent import make_client, run_agent  # noqa: E402
from ci_tools import CI_TOOL_DEFINITIONS, make_ci_tools  # noqa: E402
from config import load_config  # noqa: E402
from validate import build_fallback  # noqa: E402

MARKER = "<!-- agent1-ci-review -->"  # hidden tag so the workflow can find and update its own comment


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="the PR's base commit SHA")
    parser.add_argument("--head", required=True, help="the PR's head commit SHA")
    parser.add_argument("--test-results", required=True, help="path to the JUnit XML test report (may not exist if tests crashed)")
    parser.add_argument("--pr-number", type=int, required=True)
    parser.add_argument("--out", default="verdict.json", help="where to write the JSON verdict")
    parser.add_argument("--comment", default="comment.md", help="where to write the PR comment")
    parser.add_argument("--log", help="decision log (JSON Lines); not written if omitted")
    args = parser.parse_args()

    input_data = {
        "ci_agent_produces": "ci_output",
        "base_sha": args.base,
        "head_sha": args.head,
        "pr_number": args.pr_number,
        "test_results_path": args.test_results,
    }

    tools = make_ci_tools(input_data)

    config = load_config()
    try:
        client = make_client(config, "ci_pr")
    except ValueError as error:
        print(f"Agent unavailable: {error}")
        output = build_fallback(mode="ci_pr", reason="model_error")
    else:
        output, _ = run_agent(
            "ci_pr", input_data, client, config,
            tools, CI_TOOL_DEFINITIONS, log_path=args.log,
        )

    try:
        tests = tools["test_results"]()
    except Exception:  # noqa: BLE001 - a broken report must not stop the comment
        tests = None

    Path(args.out).write_text(json.dumps(output, indent=2))
    Path(args.comment).write_text(format_comment(output, tests))
    print(f"Verdict: risk {output['risk_level']}, fallback {output['fallback_used']}")


if __name__ == "__main__":
    main()
