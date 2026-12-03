from run_ci import MARKER, format_comment

VERDICT = {
    "risk_level": "medium",
    "endpoints_touched": ["/shipments", "/shipments/{shipment_id}"],
    "watch": "Error rate on POST /shipments after deploy.",
    "fallback_used": False,
}
FALLBACK = {"risk_level": "unknown", "endpoints_touched": [], "fallback_used": True, "fallback_reason": "timeout"}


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