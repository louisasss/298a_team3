"""Run the CI-stage agent on a pull request: review its diff and test results, write the verdict and a PR comment."""

MARKER = "<!-- agent1-ci-review -->"  # hidden tag so the workflow can find and update its own comment


def format_comment(output):
    """The PR comment for one ci_output verdict, in Markdown."""
    if output["fallback_used"]:
        return (
            f"{MARKER}\n"
            "### Agent review: unavailable\n"
            f"The agent could not review this PR ({output['fallback_reason']}). "
            "There is no agent input; review as usual.\n"
        )
    endpoints = ", ".join(f"`{e}`" for e in output["endpoints_touched"]) or "none"
    return (
        f"{MARKER}\n"
        "### Agent review (advisory, does not block merging)\n"
        f"**Risk:** {output['risk_level']}\n\n"
        f"**Endpoints touched:** {endpoints}\n\n"
        f"**Watch after merging:** {output.get('watch', '')}\n"
    )