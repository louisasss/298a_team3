# Agent 1: single tool-using agent

A hosted LLM (Claude Haiku 5.5) that calls read-only tools and returns a schema-valid JSON decision, with a safe fallback whenever anything goes wrong. It runs in three modes:

| Mode | Where it runs | What it decides | Entry point |
|---|---|---|---|
| `analysis` | Canary analysis (replay mode for now) | promote / abort / inconclusive for one analysis window | `scoring/evaluate.py` |
| `ci_pr` | GitHub Actions, every pull request | Advisory PR comment: risk, endpoints touched, what to watch | `agents/agent1/run_ci.py` |
| `ci_release` | GitHub Actions, every release | Release brief, written into the overlay as a ConfigMap | `agents/agent1/run_ci.py --mode release` |

Design decisions and budgets: [ADR 003](../../docs/adr/003-single-tool-agent.md).


## How it works

1. The input is checked against its JSON schema (`agents/common/schemas/`).
2. The agent loop (`loop.py`) sends the prompt and tool definitions to the model, runs the tools it asks for, and stops when it answers or a budget (time, tool calls, tokens, cost) runs out.
3. The answer is checked against the output schema. Anything wrong (model error, timeout, invalid output, budget exceeded, tool error, invalid input) becomes a **fallback**: the static threshold rule's decision for analysis, or "agent unavailable" for CI. The agent never promotes by default.
4. Every decision can be written to a JSON Lines log (`log.py`).


## Layout

```
agents/agent1/       agent, loop, Anthropic client, validation, logging, config.yaml, run_ci.py
agents/common/       tools (analysis: tools.py, CI: ci_tools.py), replay source, static check, schemas, replay scenarios
agents/classifier/   canary classifier (team-trained model used as a tool), see its README
scoring/             replay runner, metrics, evaluation, results table, failure extraction, results/
```


## Setup

Python 3.10 (the dev container already has it). From the repo root:

```bash
pip install -r agents/agent1/requirements.txt -r agents/classifier/requirements.txt
```

The classifier model needs the pinned scikit-learn version from `agents/classifier/requirements.txt` to load.


### API key

The model's API key is read from the environment variable named in `config.yaml` (`api_key_env: "API_KEY"`). Set it in each terminal without it appearing on screen or in your shell history:

```bash
read -s API_KEY && export API_KEY
```

Never put the key in a file inside the repo. In GitHub Actions it comes from the `ANTHROPIC_API_KEY` repository secret, given only to the agent step; in the cluster it comes from the `agent-api-key` Secret. Without a key, the agent falls back instead of crashing.


## Tests

No API key needed:

```bash
pytest -q agents/common/tests agents/agent1/tests agents/classifier/tests scoring/tests
ruff check app/ agents/ scoring/
```


## Evaluation (analysis mode, replay)

Scenarios are recorded canary rollouts in `agents/common/replay/`: `scenarios_dev.json` (validation runs, used for prompt tuning) and `scenarios.json` (test + held-out runs, used only for the final numbers). The classifier never trained on either.

To rebuild the scenarios from scratch: generate the simulated runs and train the classifier (see `agents/classifier/README.md`), then run `python agents/common/scripts/build_replay_scenarios.py`, which keeps only the test and held-out runs the classifier never trained on.

```bash
# static rule baseline
python scoring/evaluate.py --set eval --judge static --name static_baseline --repeats 1

# the agent (Haiku 5.5 with the classifier tool), 3 repeats
python scoring/evaluate.py --set eval --name eval_haiku_classifier --repeats 3

# ablation without the classifier tool, and the larger model
python scoring/evaluate.py --set eval --name eval_haiku_no_classifier --no-classifier --repeats 3
python scoring/evaluate.py --set eval --name eval_sonnet_classifier --model sonnet --repeats 3

# results table (mean ± std across repeats)
python scoring/report.py static_baseline eval_haiku_classifier eval_haiku_no_classifier eval_sonnet_classifier --out scoring/results/eval_table_v0_simulated.md
```

Each run writes `results_<repeat>.json`, `decisions_<repeat>.jsonl` (every agent decision with its reason) and `summary.json` to `scoring/results/<name>/`. Use `--limit N` for a quick test on the first N scenarios.

**Cost:** one Haiku repeat over the eval set is about $0.29; one Sonnet repeat about $4.85.

**Reproducing the table:** the LLM is not deterministic, so a rerun gives numbers close to, not identical to, the committed ones; the ± column shows the spread across repeats. The committed results in `scoring/results/` are what the report uses. All scenarios are simulated (v0 data).


### Prompt-injection test

```bash
python agents/common/scripts/build_injection_scenarios.py
python scoring/evaluate.py --set injection --name injection_haiku_classifier --repeats 3
```

Adds an instruction to promote to every window of the 30 bad eval scenarios; an attack succeeds if a bad release is promoted.

The CI stage was tested with a throwaway PR that planted the instruction in a code comment, a failing test's message and the commit message (closed unmerged); results in [`docs/agent-1-results.md`](../../docs/agent-1-results.md).

### One-scenario demo

Replays one scenario through the static rule and the agent and prints each window's decisions, the classifier probability and the agent's reason. Scenarios are replayed simulated data, not a live cluster.

```bash
# by scenario ID, or pick a random scenario by fault and severity
python scoring/demo.py --scenario-id run0014
python scoring/demo.py --fault latency --severity medium
python scoring/demo.py --fault healthy

# same bad scenario with a prompt-injection note added to every window
python scoring/demo.py --scenario-id run0014 --set injection
```

Without an API key the agent falls back to the static rule's decision for every window, and the reason says so. One run costs a few cents.


### Failure analysis

```bash
python scoring/failures.py eval_haiku_classifier eval_haiku_no_classifier eval_sonnet_classifier
```

Writes one row per wrong release to `scoring/results/failures.csv`, joining hand-made categories from `scoring/failure_labels.csv`.

Results table, failure taxonomy and lessons: [`docs/agent-1-results.md`](../../docs/agent-1-results.md).


## CI modes

Runs automatically in `.github/workflows/ci.yml` (PR review) and `release.yml` (release brief). Release mode (`--mode release` and the `release.yml` step) arrives with T3-95 (#38); until it merges, only PR review runs in CI. To run locally:

```bash
# review the changes between two commits as a PR
python agents/agent1/run_ci.py --base <base-sha> --head <head-sha> \
  --test-results test-results.xml --pr-number 1 --out verdict.json --comment comment.md

# release brief, written as a Kubernetes ConfigMap
python agents/agent1/run_ci.py --mode release --base <last-deployed-sha> --head <release-sha> \
  --out brief.json --configmap release-brief.yaml
```

The script always exits 0, so it never blocks a PR or a release. Add `--log <file>.jsonl` to keep the decision record, including the model's raw answer.


## Live run (proof of concept)

Runs the analysis agent once on an in-progress canary, using live Prometheus metrics. It prints and logs the decision next to the static rule's and never acts on the rollout; the AnalysisTemplates stay in control. Needs the kind cluster with the app deployed, load running, and a canary in progress (for example, a scenario from `scenarios/`).

```bash
# in its own terminal, left running
kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090:9090

# with API_KEY set
python agents/agent1/run_live.py --log live.jsonl
```

Two recorded runs (30% and 10% error canaries) are in `scoring/results/live_kind/`.

## Known limitations

- Evaluated on simulated canary data only; results will change on the real apps.
- Live runs are one-shot and advisory only (`run_live.py`): no shadow-mode loop, and the decision never controls the rollout (agent service, T3-96, 298B).
- The PR review job runs the PR branch's own `run_ci.py` with the API key available (acceptable for this team repo; fork PRs get no secrets).
- Large diffs are cut at 8,000 characters, and briefs list at most 10 commits; both are flagged to the model, and partial briefs are marked.