from pathlib import Path

import joblib
import pandas as pd
from features import compute_features

MODEL_PATH = Path(__file__).parent / "results" / "canary_classifier.joblib"

_bundle = None


def load_bundle():
    """Load the saved model, feature list and version once, then reuse it."""
    global _bundle
    if _bundle is None:
        _bundle = joblib.load(MODEL_PATH)
    return _bundle


def windows_to_frame(windows):
    """Build the merged canary/stable table (columns ending _c and _s) that compute_features expects."""
    rows = []
    for w in windows:
        row = {"run_id": "live", "window": w["window"], "weight_c": w["weight"]} #run_id=live, keep all live in same canary window
        row.update({f"{key}_c": value for key, value in w["canary"].items()}) #add _c to canary rows
        row.update({f"{key}_s": value for key, value in w["stable"].items()}) #add _s to stable rows
        rows.append(row)
    return pd.DataFrame(rows)


def has_traffic(window):
    """True if both canary and stable served at least one request in this window."""
    return window["canary"]["requests"] > 0 and window["stable"]["requests"] > 0


def canary_classifier(current, previous=None):
    """Score the current analysis window. Returns the classifier object from analysis_output."""
    if not has_traffic(current):
        return {"called": False}
    windows = [previous, current] if previous and has_traffic(previous) else [current]

    bundle = load_bundle()
    features = compute_features(windows_to_frame(windows))
    latest = features[bundle["features"]].iloc[[-1]]
    probability = float(bundle["model"].predict_proba(latest)[0, 1])
    return {
        "called": True,
        "prediction": "faulty" if probability >= 0.5 else "healthy",
        "probability": round(probability, 4),
        "model_version": bundle["version"],
    }
