import tools  # noqa: F401  (adds the classifier folder to the import path)
from features import compute_features
from tool import has_traffic, windows_to_frame

MAX_ERROR_RATE_DIFF = 0.01   # canary error rate at most 1 point above stable
MAX_P95_RATIO = 2.0          # canary p95 latency at most 2x stable


def static_decision(source):
    """The fixed threshold rule (like Argo's AnalysisTemplate) for the current window: abort, promote, or None if no data."""
    current = source.window_metrics(source.current_window)
    if not has_traffic(current):
        return None
    features = compute_features(windows_to_frame([current])).iloc[-1]
    if features["error_rate_diff"] > MAX_ERROR_RATE_DIFF or features["p95_ratio"] > MAX_P95_RATIO:
        return "abort"
    return "promote"