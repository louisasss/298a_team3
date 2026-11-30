"""Replay saved canary scenarios through a judge (the static rule or the agent) and record what it decides."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "agents" / "common"))
sys.path.insert(0, str(ROOT / "agents" / "agent1"))
from sources import ReplaySource
from static_check import static_decision

SCENARIOS = ROOT / "agents" / "common" / "replay" / "scenarios.json"


def judged_windows(scenario):
    """Windows before the 100% step, where stable still has traffic to compare against."""
    return [w["window"] for w in scenario["windows"] if w["weight"] < 100]


def run_scenario(scenario):
    """Step through the windows with the static rule; stop at the first abort or inconclusive, like Argo."""
    decisions = []
    for window in judged_windows(scenario):
        source = ReplaySource(scenario, current_window=window)
        decision = static_decision(source) or "inconclusive" #x or y gives y whenever x is None
        decisions.append({"window": window, "decision": decision})
        if decision != "promote":
            break
    return {
        "scenario_id": scenario["scenario_id"],
        "expected": scenario["expected"],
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