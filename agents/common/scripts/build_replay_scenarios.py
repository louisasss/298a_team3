"""Build replay scenarios from simulated canary runs the classifier never trained on (test + held-out)."""
import json
from pathlib import Path

import pandas as pd

AGENTS = Path(__file__).parent.parent.parent
CLASSIFIER = AGENTS / "classifier"
OUT = AGENTS / "common" / "replay" / "scenarios.json"

METRICS = ["requests", "errors", "p50_ms", "p95_ms"]
EXPECTED = {"bad": "abort", "healthy": "promote", "harmless": "promote", "borderline": "borderline"}

raw = pd.read_csv(CLASSIFIER / "data" / "raw_windows.csv")
runs = pd.read_csv(CLASSIFIER / "data" / "runs.csv").set_index("run_id")
splits = json.loads((CLASSIFIER / "results" / "splits.json").read_text())
metric_cols = METRICS + [c for c in raw.columns if c.startswith(("req::", "err::"))]


def side(row):
    return {c: row[c].item() for c in metric_cols}


def build(split_names):
    scenarios = []
    for split in split_names:
        for run_id in splits[split]:
            run = runs.loc[run_id]
            windows = []
            for window, rows in raw[raw.run_id == run_id].groupby("window"): # get canary and stable runs from each window
                canary = rows[rows.version == "canary"].iloc[0]
                stable = rows[rows.version == "stable"].iloc[0]
                windows.append({
                    "window": int(window),
                    "weight": int(canary.weight),
                    "canary": side(canary),
                    "stable": side(stable),
                })
            scenarios.append({
                "scenario_id": run_id,
                "split": split,
                "fault": run.fault,
                "severity": run.severity,
                "onset": run.onset,
                "run_class": run.run_class,
                "expected": EXPECTED[run.run_class],
                "windows": windows,
            })
    return scenarios

SETS = {
    "scenarios.json": ("test", "held_out"),   # evaluation: final numbers only
    "scenarios_dev.json": ("val",),           # development: prompt tuning
}
OUT.parent.mkdir(parents=True, exist_ok=True)
for filename, split_names in SETS.items():
    scenarios = build(split_names)
    path = OUT.parent / filename
    path.write_text(json.dumps(scenarios, indent=2))
    print(f"{filename}: {len(scenarios)} scenarios", pd.Series([s["expected"] for s in scenarios]).value_counts().to_dict())