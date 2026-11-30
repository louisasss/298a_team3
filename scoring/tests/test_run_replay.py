import json

from config import load_config
from llm import FakeLLMClient, LLMResponse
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