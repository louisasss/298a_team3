import copy
import json
from pathlib import Path

import pytest
from tool import canary_classifier

CASES = json.loads((Path(__file__).parent / "fixtures" / "tool_windows.json").read_text())


# test: on real saved windows, the tool gives the same probability as the offline model
@pytest.mark.parametrize("case", CASES, ids=lambda c: f"label{c['label']}") # run one test function once per item in CASES (once for healthy, once for faulty)
def test_matches_offline_model(case):
    result = canary_classifier(case["current"], case["previous"])
    assert result["called"] is True
    assert result["probability"] == pytest.approx(case["offline_probability"], abs=1e-4)
    assert result["prediction"] == ("faulty" if case["offline_probability"] >= 0.5 else "healthy")


# test: the first window (no previous) still gets a score
def test_first_window():
    case = CASES[0]
    result = canary_classifier(case["current"])
    assert result["called"] is True
    assert 0 <= result["probability"] <= 1


# test: a current window with no traffic is not scored
def test_no_traffic_not_scored():
    current = copy.deepcopy(CASES[0]["current"]) # make copy off nested dict to protect shared CASES data
    current["canary"]["requests"] = 0
    assert canary_classifier(current, CASES[0]["previous"]) == {"called": False}


# test: a previous window with no traffic is ignored, as if it were the first window
def test_previous_without_traffic_ignored():
    case = CASES[0]
    previous = copy.deepcopy(case["previous"])
    previous["stable"]["requests"] = 0
    assert canary_classifier(case["current"], previous) == canary_classifier(case["current"])


def without_route(window, route):
    """A copy of a window with one route's request and error counters removed from canary and stable."""
    window = copy.deepcopy(window)
    for side in ("canary", "stable"):
        window[side].pop(f"req::{route}", None)
        window[side].pop(f"err::{route}", None)
    return window


# a route whose counters are missing is skipped: the tool still scores the window from the other metrics
def test_missing_route_counters_still_scored():
    case = CASES[0]
    route = "POST /shipments"
    result = canary_classifier(without_route(case["current"], route), without_route(case["previous"], route))
    assert result["called"] is True
    assert 0 <= result["probability"] <= 1


# only one counter missing (errors on the canary side) is enough to skip that route, not crash
def test_partly_missing_route_counter_still_scored():
    case = CASES[0]
    current = copy.deepcopy(case["current"])
    del current["canary"]["err::POST /shipments"]
    result = canary_classifier(current, case["previous"])
    assert result["called"] is True


# with no route counters at all (e.g. another service), the window is still scored from the overall metrics
def test_no_route_counters_still_scored():
    case = CASES[0]
    current, previous = case["current"], case["previous"]
    for route in ("POST /shipments", "GET /shipments/{shipment_id}", "PATCH /shipments/{shipment_id}/status"):
        current, previous = without_route(current, route), without_route(previous, route)
    result = canary_classifier(current, previous)
    assert result["called"] is True
    assert 0 <= result["probability"] <= 1