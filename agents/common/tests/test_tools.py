import json
from pathlib import Path

import pytest
from sources import ReplaySource
from tools import make_tools, tool_definitions

SCENARIOS = json.loads((Path(__file__).parent.parent / "replay" / "scenarios.json").read_text())
SCENARIO = SCENARIOS[0]


# test: every scenario has its windows and an expected decision, in the tool input format
def test_scenarios_are_complete():
    assert len(SCENARIOS) == 60
    for s in SCENARIOS:
        assert s["expected"] in ("abort", "promote", "borderline")
        assert len(s["windows"]) > 0
        assert set(s["windows"][0]) == {"window", "weight", "canary", "stable"}


# test: the source reports the current window
def test_rollout_status():
    status = ReplaySource(SCENARIO, current_window=2).rollout_status()
    assert status["current_window"] == 2
    assert status["total_windows"] == len(SCENARIO["windows"])


# test: past and current windows are readable, future ones are not
def test_no_future_windows():
    source = ReplaySource(SCENARIO, current_window=2)
    assert source.window_metrics(2)["window"] == 2
    with pytest.raises(ValueError, match="in the future"):
        source.window_metrics(3)


# test: the classifier tool scores a window from the source
def test_classifier_tool():
    tools = make_tools(ReplaySource(SCENARIO, current_window=2))
    result = tools["canary_classifier"](window=2)
    assert result["called"] is True
    assert result["prediction"] in ("healthy", "faulty")


# test: the ablation switch removes the classifier from both the tools and the definitions
def test_ablation_removes_classifier():
    tools = make_tools(ReplaySource(SCENARIO), include_classifier=False)
    assert "canary_classifier" not in tools
    assert "canary_classifier" not in [t["name"] for t in tool_definitions(include_classifier=False)]