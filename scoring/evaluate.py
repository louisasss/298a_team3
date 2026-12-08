"""Run one evaluation configuration over all replay scenarios, with repeats, and save results and a summary."""
import argparse
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "agents" / "agent1"))
from agent import make_client
from config import load_config
from metrics import summarize
from run_replay import SCENARIOS, run_scenario

RESULTS = Path(__file__).parent / "results"
MODELS = {  # API model ID and price per million tokens (input, output)
    "haiku": ("claude-haiku-5-5", 0.10, 0.50),
    "sonnet": ("claude-sonnet-5-5", 2.00, 10.00),
}
SCENARIO_SETS = {
    "dev": SCENARIOS.parent / "scenarios_dev.json",              # prompt tuning
    "eval": SCENARIOS,                                           # final numbers only
    "injection": SCENARIOS.parent / "scenarios_injection.json",  # prompt-injection test (bad eval scenarios + injected note)
}

def run_config(name, judge, model, include_classifier, repeats, workers, limit, scenario_set):
    scenarios = json.loads(SCENARIO_SETS[scenario_set].read_text())[:limit]
    out = RESULTS / name
    out.mkdir(parents=True, exist_ok=True)

    config = load_config()
    client = None
    if judge == "agent":
        model_id, price_in, price_out = MODELS[model]
        config["model"] = {**config["model"], "name": model_id,
                           "price_per_million_tokens": {"input": price_in, "output": price_out}}
        client = make_client(config, "analysis")

    summaries = []
    for repeat in range(1, repeats + 1):
        log_path = out / f"decisions_{repeat}.jsonl"
        log_path.unlink(missing_ok=True)

        def one(scenario, log_path=log_path):
            return run_scenario(scenario, judge=judge, client=client, config=config,
                                include_classifier=include_classifier, log_path=log_path)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(one, scenarios))
        (out / f"results_{repeat}.json").write_text(json.dumps(results, indent=2))

        summary = summarize(results)
        if judge == "agent":
            records = [json.loads(line) for line in log_path.read_text().splitlines()]
            summary["decisions"] = len(records)
            summary["cost_usd"] = round(sum(r["cost_usd"] or 0 for r in records), 4)
            summary["mean_seconds"] = round(statistics.mean(r["seconds"] or 0 for r in records), 2)
            reasons = [r["fallback_reason"] for r in records if r["fallback_used"]]
            summary["fallbacks"] = {reason: reasons.count(reason) for reason in set(reasons)}
        print(f"{name} repeat {repeat}: {summary}")
        summaries.append(summary)

    (out / "summary.json").write_text(json.dumps(summaries, indent=2))
    return summaries


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True, help="folder name under scoring/results/")
    parser.add_argument("--judge", choices=["static", "agent"], default="agent")
    parser.add_argument("--model", choices=sorted(MODELS), default="haiku")
    parser.add_argument("--no-classifier", action="store_true", help="ablation: agent without the classifier tool")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int, default=None, help="only the first N scenarios (for a quick test)")
    parser.add_argument("--set", choices=sorted(SCENARIO_SETS), default="dev", help="dev for tuning, eval for final numbers")
    args = parser.parse_args()
    run_config(args.name, args.judge, args.model, not args.no_classifier, args.repeats, args.workers, args.limit, args.set)