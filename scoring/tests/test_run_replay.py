import json

from config import load_config
from llm import FakeLLMClient, LLMResponse
from metrics import summarize
from report import cell
from run_replay import SCENARIOS, judged_windows, run_scenario

CONFIG = load_config()
SCENARIO = next(s for s in json.loads(SCENARIOS.read_text()) if s["scenario_id"] == "run0014")


def answer(decision):
    """A scripted model answer with the given decision."""
    return LLMResponse(text=json.dumps({
        "decision": decision, "reason": "scripted", "confidence": 0.9, "fallback_used": False,
    }))


# test: only windows before the 100% step are judged
def test_judged_windows_skip_full_traffic():
    assert judged_windows(SCENARIO) == [0, 1, 2, 3, 4, 5]


# test: the static rule promotes run0014 at every window (the baseline miss)
def test_static_judge():
    result = run_scenario(SCENARIO)
    assert result["outcome"] == "promote"
    assert result["decided_at_window"] == 5
    assert len(result["decisions"]) == 6


# test: the first abort stops the rollout, and the static decision is recorded alongside
def test_agent_abort_stops():
    fake = FakeLLMClient([answer("abort")])
    result = run_scenario(SCENARIO, judge="agent", client=fake, config=CONFIG)
    assert result["outcome"] == "abort"
    assert result["decided_at_window"] == 0
    assert result["decisions"] == [{"window": 0, "decision": "abort", "static": "promote"}]


# test: promoting every window promotes the release
def test_agent_promotes_all_windows():
    fake = FakeLLMClient([answer("promote") for _ in range(6)])
    result = run_scenario(SCENARIO, judge="agent", client=fake, config=CONFIG)
    assert result["outcome"] == "promote"
    assert len(fake.calls) == 6


# test: when the model fails, the fallback uses the static decision
def test_agent_failure_falls_back_to_static():
    fake = FakeLLMClient([RuntimeError("provider down") for _ in range(6)])
    result = run_scenario(SCENARIO, judge="agent", client=fake, config=CONFIG)
    assert [d["decision"] for d in result["decisions"]] == [d["static"] for d in result["decisions"]]


# test: summarize counts each kind of outcome correctly
def test_summarize_counts():
    results = [
        {"expected": "abort", "outcome": "abort", "decided_at_window": 1},       # caught
        {"expected": "abort", "outcome": "promote", "decided_at_window": 5},     # missed bad
        {"expected": "promote", "outcome": "promote", "decided_at_window": 5},   # correct
        {"expected": "promote", "outcome": "abort", "decided_at_window": 2},     # false rollback
        {"expected": "promote", "outcome": "inconclusive", "decided_at_window": 0},
        {"expected": "borderline", "outcome": "abort", "decided_at_window": 3},  # excluded
    ]
    s = summarize(results)
    assert s["scenarios"] == 5
    assert s["accuracy"] == 2 / 5
    assert s["missed_bad"] == 1
    assert s["false_rollbacks"] == 1
    assert s["inconclusive"] == 1
    assert s["mean_detection_window"] == 1


# test: a table cell shows mean ± spread for repeats, a single value for one run, and a dash for no data
def test_report_cell():
    assert cell([0.9, 0.92, 0.88], "{:.2f}") == "0.90 ± 0.02"
    assert cell([0.77], "{:.2f}") == "0.77"
    assert cell([None], "{:.2f}") == "–"
