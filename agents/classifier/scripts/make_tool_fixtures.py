"""Save a few real windows and the offline model's probability for them, as test fixtures for tool.py."""
import json
import sys
from pathlib import Path

import pandas as pd

CLASSIFIER = Path(__file__).parent.parent
sys.path.insert(0, str(CLASSIFIER))
from tool import load_bundle  # noqa: E402

METRICS = ["requests", "errors", "p50_ms", "p95_ms"]

raw = pd.read_csv(CLASSIFIER / "data" / "raw_windows.csv")
features = pd.read_csv(CLASSIFIER / "data" / "features.csv")
metric_cols = METRICS + [c for c in raw.columns if c.startswith(("req::", "err::"))]
bundle = load_bundle()


def window_dict(run_id, window):
    """Rebuild window from CSV into tool's input format"""
    rows = raw[(raw.run_id == run_id) & (raw.window == window)]
    canary = rows[rows.version == "canary"].iloc[0]
    stable = rows[rows.version == "stable"].iloc[0]
    return {
        "window": int(window),
        "weight": int(canary.weight),
        "canary": {c: canary[c].item() for c in metric_cols},
        "stable": {c: stable[c].item() for c in metric_cols},
    }


cases = []
for label in (0, 1):                                    # one healthy and one faulty window
    row = features[(features.label == label) & (features.window > 0)].iloc[0]
    offline = bundle["model"].predict_proba(row[bundle["features"]].to_frame().T)[0, 1] # model probability computed from training features (number tool has to match)
    cases.append({
        "run_id": row.run_id,
        "label": int(label),
        "previous": window_dict(row.run_id, row.window - 1), 
        "current": window_dict(row.run_id, row.window),
        "offline_probability": float(offline),
    })

out = CLASSIFIER / "tests" / "fixtures" / "tool_windows.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(cases, indent=2))
print(f"{len(cases)} cases written to {out}")