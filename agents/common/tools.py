import sys
from pathlib import Path

CLASSIFIER = Path(__file__).parent.parent / "classifier"
sys.path.insert(0, str(CLASSIFIER))
#rename canary_classifier to avoid name clash
from tool import canary_classifier as score_window  # noqa: E402


def make_tools(source, include_classifier=True):
    """The read-only analysis tools, bound to one data source (replay now, live cluster later)."""

    def rollout_status():
        return source.rollout_status()

    def canary_metrics(window):
        return source.window_metrics(window)

    def canary_classifier(window):
        current = source.window_metrics(window)
        previous = source.window_metrics(window - 1) if window > 0 else None
        return score_window(current, previous)

    tools = {"rollout_status": rollout_status, "canary_metrics": canary_metrics}
    if include_classifier:
        tools["canary_classifier"] = canary_classifier
    return tools

TOOL_DEFINITIONS = [
    {
        "name": "rollout_status",
        "description": "Current state of the canary rollout: the current analysis window, the canary's traffic weight (%), and the total number of windows.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "canary_metrics",
        "description": (
            "Request counts, error counts and p50/p95 latency (ms) for the canary and the stable version in one "
            "analysis window, overall and per route (req::<route>, err::<route>). Only the current or earlier windows are available."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"window": {"type": "integer", "description": "Window number, from 0 to the current window."}},
            "required": ["window"],
            "additionalProperties": False,
        },
    },
    {
        "name": "canary_classifier",
        "description": (
            "Team-trained model that scores one analysis window: returns the probability the canary is faulty and a "
            "healthy/faulty prediction. Returns called=false if the window has no traffic."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"window": {"type": "integer", "description": "Window number, from 0 to the current window."}},
            "required": ["window"],
            "additionalProperties": False,
        },
    },
]


def tool_definitions(include_classifier=True):
    """Definitions sent to the model. include_classifier=False is the ablation without the classifier tool."""
    return [t for t in TOOL_DEFINITIONS if include_classifier or t["name"] != "canary_classifier"]
