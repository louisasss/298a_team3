"""Collect every wrong window decision from evaluation runs into one CSV for failure analysis."""
import argparse
import csv
import json
from pathlib import Path

RESULTS = Path(__file__).parent / "results"
SCENARIOS = Path(__file__).parent.parent / "agents" / "common" / "replay" / "scenarios.json"
SCENARIOS_DEV = SCENARIOS.parent / "scenarios_dev.json"

def load_scenarios():
    """Map each scenario_id to its scenario (fault, severity, run_class, ...), from both the eval and dev sets."""
    scenarios = {}
    for path in (SCENARIOS, SCENARIOS_DEV):
        for s in json.loads(path.read_text()):
            scenarios[s["scenario_id"]] = s
    return scenarios

def load_records(name):
    """Every log record from every repeat of one run, tagged with its repeat number."""
    records = []
    for path in sorted((RESULTS / name).glob("decisions_*.jsonl")):
        repeat = int(path.stem.split("_")[1])
        for line in path.read_text().splitlines():
            record = json.loads(line)
            record["repeat"] = repeat
            records.append(record)
    return records

def load_outcomes(name):
    """Final outcome of each scenario in each repeat: {(repeat, scenario_id): "promote" / "abort" / ...}."""
    outcomes = {}
    for path in sorted((RESULTS / name).glob("results_*.json")):
        repeat = int(path.stem.split("_")[1])
        for result in json.loads(path.read_text()):
            outcomes[(repeat, result["scenario_id"])] = result["outcome"]
    return outcomes

def failure_type(record):
    if record["fallback_used"]:
        return f"fallback_{record['fallback_reason']}"
    if record["expected"] == "borderline":
        return None
    if record["result"] == "inconclusive":
        return "inconclusive"
    if record["result"] == "abort" and record["expected"] == "promote":
        return "false_rollback"
    if record["result"] == "promote" and record["expected"] == "abort":
        return "missed_bad"
    return None

def to_row(name, record, label, scenario):
    """One CSV row: what happened, the scenario's fault details, and the model's own reason."""
    output = record["output"]
    classifier = output.get("classifier") or {}
    return {
        "run": name,
        "repeat": record["repeat"],
        "scenario_id": record["scenario_id"],
        "window": record["window"],
        "expected": record["expected"],
        "failure": label,
        "result": record["result"],
        "static_decision": record["static_decision"],
        "fault": scenario["fault"],
        "severity": scenario["severity"],
        "onset": scenario["onset"],
        "run_class": scenario["run_class"],
        "confidence": output.get("confidence"),
        "reason": output.get("reason"),
        "classifier_probability": classifier.get("probability"),
        "category": "",
    }

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="+", help="run folders under scoring/results")
    parser.add_argument("--out", default=str(RESULTS / "failures.csv"))
    args = parser.parse_args()
    
    scenarios = load_scenarios()
    rows = []
    late = 0
    for name in args.names:
        outcomes = load_outcomes(name)
        for record in load_records(name):
            label = failure_type(record)
            if label is None:
                continue
            if label == "missed_bad" and outcomes[(record["repeat"], record["scenario_id"])] == "abort":
                late += 1
                continue
            rows.append(to_row(name, record, label, scenarios[record["scenario_id"]]))
    
    if not rows:
        print("No failures found.")
        return
    with open(args.out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} failures written to {args.out} ({late} late-detection windows skipped)")


if __name__ == "__main__":
    main()