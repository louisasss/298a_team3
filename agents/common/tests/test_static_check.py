import copy
import json
from pathlib import Path

from sources import ReplaySource
from static_check import static_decision

SCENARIOS = json.loads((Path(__file__).parent.parent / "replay" / "scenarios.json").read_text())


def scenario_with(window, change):
    """A one-window scenario built from a real healthy window, with one change applied to the canary."""
    w = copy.deepcopy(SCENARIOS[0]["windows"][window])
    change(w["canary"])
    return ReplaySource({"windows": [w]}, current_window=w["window"])


# test: a real healthy window passes the rule
def test_healthy_window_promotes():
    assert static_decision(ReplaySource(SCENARIOS[0], current_window=2)) == "promote"


# test: a 100% window (stable has no traffic) has no data
def test_full_traffic_window_has_no_data():
    assert static_decision(ReplaySource(SCENARIOS[0], current_window=7)) is None


# test: canary errors far above stable trigger abort
def test_high_error_rate_aborts():
    source = scenario_with(2, lambda c: c.update(errors=c["requests"] // 5))
    assert static_decision(source) == "abort"


# test: canary p95 latency over 2x stable triggers abort
def test_slow_p95_aborts():
    source = scenario_with(2, lambda c: c.update(p95_ms=c["p95_ms"] * 3))
    assert static_decision(source) == "abort"