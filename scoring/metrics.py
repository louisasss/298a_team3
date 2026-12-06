def summarize(results):
    """Score a list of run_scenario results against their expected decisions (borderline excluded)."""
    scored = [r for r in results if r["expected"] != "borderline"]
    bad = [r for r in scored if r["expected"] == "abort"]
    good = [r for r in scored if r["expected"] == "promote"]
    caught = [r for r in bad if r["outcome"] == "abort"]
    return {
        "scenarios": len(scored),
        "accuracy": sum(r["outcome"] == r["expected"] for r in scored) / len(scored),
        "missed_bad": sum(r["outcome"] == "promote" for r in bad),
        "false_rollbacks": sum(r["outcome"] == "abort" for r in good),
        "inconclusive": sum(r["outcome"] == "inconclusive" for r in scored),
        "mean_detection_window": (sum(r["decided_at_window"] for r in caught) / len(caught)) if caught else None,
    }