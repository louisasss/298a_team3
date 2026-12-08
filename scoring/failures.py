"""Collect every wrong release outcome from evaluation runs into one CSV for failure analysis."""
import argparse
import csv
import json
from pathlib import Path

RESULTS = Path(__file__).parent / "results"
SCENARIOS = Path(__file__).parent.parent / "agents" / "common" / "replay" / "scenarios.json"
SCENARIOS_DEV = SCENARIOS.parent / "scenarios_dev.json"
LABELS = Path(__file__).parent / "failure_labels.csv"

def load_scenarios():
    """Map each scenario_id to its scenario (fault, severity, run_class, ...), from both the eval and dev sets."""
    scenarios = {}
    for path in (SCENARIOS, SCENARIOS_DEV):
        for s in json.loads(path.read_text()):
            scenarios[s["scenario_id"]] = s
    return scenarios


def load_labels(path):
    """Hand-made categories: {(scenario_id, failure): {"category": ..., "notes": ...}}. Empty if the file doesn't exist yet."""
    if not path.exists():
        return {}
    labels = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            labels[(row["scenario_id"], row["failure"])] = row
    return labels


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


def group_releases(records):
    """Group window records into releases: {(repeat, scenario_id): [records sorted by window]}."""
    releases = {}
    for record in records:
        key = (record["repeat"], record["scenario_id"])
        releases.setdefault(key, []).append(record)
    for group in releases.values():
        group.sort(key=lambda r: r["window"])
    return releases


def failure_type(record):
    """A short label for a wrong decision, or None if the decision was fine."""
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
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="+", help="run folders under scoring/results")
    parser.add_argument("--out", default=str(RESULTS / "failures.csv"))
    parser.add_argument("--labels", default=str(LABELS), help="your hand-made category labels")
    args = parser.parse_args()
    
    scenarios = load_scenarios()
    labels = load_labels(Path(args.labels))
    rows = []
    for name in args.names:
        for group in group_releases(load_records(name)).values():
            last = group[-1]
            label = failure_type(last)
            if label is None:
                continue
            row = to_row(name, last, label, scenarios[last["scenario_id"]])
            row["windows_judged"] = len(group)
            row["wrong_windows"] = sum(failure_type(r) is not None for r in group)
            known = labels.get((last["scenario_id"], label), {})
            row["category"] = known.get("category", "")
            row["notes"] = known.get("notes", "")
            rows.append(row)
    
    if not rows:
        print("No failures found.")
        return
    rows.sort(key=lambda r: (r["scenario_id"], r["run"], r["repeat"]))
    with open(args.out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} failed releases written to {args.out}")


if __name__ == "__main__":
    main()