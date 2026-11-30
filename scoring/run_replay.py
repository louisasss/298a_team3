"""Replay saved canary scenarios through a judge (the static rule or the agent) and record what it decides."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "agents" / "common"))
sys.path.insert(0, str(ROOT / "agents" / "agent1"))
from agent import run_agent
from sources import ReplaySource
from static_check import static_decision
from tools import make_tools, tool_definitions

SCENARIOS = ROOT / "agents" / "common" / "replay" / "scenarios.json"


def judged_windows(scenario):
    """Windows before the 100% step, where stable still has traffic to compare against."""
    return [w["window"] for w in scenario["windows"] if w["weight"] < 100]


def run_scenario(scenario, judge="static", client=None, config=None, include_classifier=True, log_path=None):
    """Step through the windows with a judge ("static" or "agent"); stop at the first abort or inconclusive, like Argo."""
    decisions = []
    for window in judged_windows(scenario):
        source = ReplaySource(scenario, current_window=window)
        static = static_decision(source)
        if judge == "static":
            decision = static or "inconclusive"
        else:
            input_data = {
                "canary_pod_hash": f"{scenario['scenario_id']}-canary",
                "stable_pod_hash": f"{scenario['scenario_id']}-stable",
                "rollout_name": "parcelpost",
                "namespace": "replay",
            }
            output, _ = run_agent(
                "analysis", input_data, client, config,
                make_tools(source, include_classifier), tool_definitions(include_classifier),
                static_decision=static, log_path=log_path,
                extra={"scenario_id": scenario["scenario_id"], "window": window,
                       "expected": scenario["expected"], "include_classifier": include_classifier},
            )
            decision = output["decision"]
        decisions.append({"window": window, "decision": decision, "static": static})
        if decision != "promote":
            break
    return {
        "scenario_id": scenario["scenario_id"],
        "expected": scenario["expected"],
        "judge": judge,
        "include_classifier": include_classifier,
        "outcome": decisions[-1]["decision"],
        "decided_at_window": decisions[-1]["window"],
        "decisions": decisions,
    }


if __name__ == "__main__":
    scenarios = json.loads(SCENARIOS.read_text())
    results = [run_scenario(s) for s in scenarios]
    for r in results[:5]:
        print(r["scenario_id"], r["expected"], "->", r["outcome"], "at window", r["decided_at_window"])
    correct = sum(r["outcome"] == r["expected"] for r in results if r["expected"] != "borderline")
    scored = sum(r["expected"] != "borderline" for r in results)
    print(f"static rule: {correct}/{scored} correct (borderline excluded)")