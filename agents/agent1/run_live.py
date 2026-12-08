"""One live canary decision from Prometheus (T3-96 proof of concept).

Reads the rollout's canary and stable pod hashes from Argo, serves their recent metrics as analysis windows,
and runs the agent once. It only prints and logs the decision: it never acts on the rollout.
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "common"))
from agent import make_client, run_agent  # noqa: E402
from config import load_config  # noqa: E402
from live_source import LiveSource, PrometheusUnavailable, has_samples  # noqa: E402
from static_check import static_decision  # noqa: E402
from tools import make_tools, tool_definitions  # noqa: E402


def kubectl_json(*args):
    result = subprocess.run(["kubectl", *args, "-o", "json"], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def rollout_state(name, namespace):
    """Canary and stable pod hashes, the canary's traffic weight, and the rollout phase, from Argo's status."""
    status = kubectl_json("get", "rollout", name, "-n", namespace)["status"]
    weight = status.get("canary", {}).get("weights", {}).get("canary", {}).get("weight", 0)
    return {"canary_hash": status["currentPodHash"], "stable_hash": status["stableRS"],
            "weight": weight, "phase": status.get("phase")}


def canary_age_seconds(pod_hash, namespace):
    """Seconds since the oldest canary pod started."""
    pods = kubectl_json("get", "pods", "-n", namespace, "-l", f"rollouts-pod-template-hash={pod_hash}")["items"]
    starts = [pod["status"]["startTime"] for pod in pods if pod["status"].get("startTime")]
    if not starts:
        return 0
    started = datetime.fromisoformat(min(starts).replace("Z", "+00:00"))
    return (datetime.now(timezone.utc) - started).total_seconds()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prometheus", default="http://localhost:9090")
    parser.add_argument("--rollout", default="app")
    parser.add_argument("--namespace", default="default")
    parser.add_argument("--window-seconds", type=int, default=120)
    parser.add_argument("--no-classifier", action="store_true")
    parser.add_argument("--log", help="append the decision record to this JSON Lines file")
    args = parser.parse_args()

    state = rollout_state(args.rollout, args.namespace)
    if state["canary_hash"] == state["stable_hash"]:
        print(f"No canary in progress (rollout phase: {state['phase']}). Start a release first.")
        return
    age = canary_age_seconds(state["canary_hash"], args.namespace)
    current_window = max(0, int(age // args.window_seconds) - 1)  # last complete window since the canary started

    source = LiveSource(args.prometheus, state["canary_hash"], state["stable_hash"], state["weight"],
                        current_window, args.window_seconds)
    try:
        window = source.window_metrics(current_window)
    except PrometheusUnavailable as error:
        print(f"{error}\nStart the port-forward in another terminal and try again:\n"
              "  kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090:9090")
        sys.exit(1)
    if not has_samples(window):
        print(f"No shipment traffic in window {current_window} (canary {window['canary']['requests']}, "
              f"stable {window['stable']['requests']} requests), so there is nothing to judge; the model was not called. "
              "Check the load generator is running (make load ACTION=start) and wait for a full window.")
        sys.exit(1)
    include_classifier = not args.no_classifier
    input_data = {
        "canary_pod_hash": state["canary_hash"],
        "stable_pod_hash": state["stable_hash"],
        "rollout_name": args.rollout,
        "namespace": args.namespace,
    }
    config = load_config()
    static = static_decision(source)
    output, _ = run_agent(
        "analysis", input_data, make_client(config, "analysis"), config,
        make_tools(source, include_classifier), tool_definitions(include_classifier),
        static_decision=static, log_path=args.log,
        extra={"source": "live", "window": current_window, "canary_weight": state["weight"]},
    )

    print(f"Canary {state['canary_hash']} vs stable {state['stable_hash']} at {state['weight']}% traffic, "
          f"window {current_window} ({int(age)} s since the canary started)")
    print(f"Static rule: {static or 'no data'}")
    print(f"Agent:       {output['decision']} (confidence {output.get('confidence')}, fallback {output['fallback_used']})")
    print(f"Reason:      {output['reason']}")


if __name__ == "__main__":
    main()