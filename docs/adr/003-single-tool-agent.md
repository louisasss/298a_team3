# ADR 003: Single tool-using agent

**Status:** Accepted (model: Claude Haiku 5.5, agreed by the team Dec 2, 2026)
**Date:** 2026-11-03; updated 2026-12-03
**Author:** Louisa Stumpf
**Deciders:** Louisa Stumpf, Akshit Tyagi, Sang Ah Lee, Pragya Priyadarshini

## Context
Our project involves developing a single tool-using agent in a CI/CD pipeline to compare against three other more complex agents to be made in 298B. The Agent runs at two stages within the pipeline. First in the GitHub Actions test stage acting as a reviewer leaving notes about the test results for each PR and a release brief for each release. Second in the Argo Rollouts canary analysis stage acting as a judge that analyzes performance during the canary rollout and returns a decision: promote, abort, or inconclusive. There is no GPU in the CI runner or the cluster therefore the team must decide on a hosted LLM. Professor confirmed that adding a trained classifier as a tool is needed to meet the requirements. (See guidelines "It must be trained, fine-tuned or adapted by your team — a hosted API call is not one of your four models.”)

## Decision Drivers
1. Reliable tool calling - Agent performance relies on properly selecting, calling, and reading the results of our tools. Model must reliably return well-formed arguments.
2. Valid structured JSON output every time - Agent requires reliable JSON outputs, to ensure this we select a provider that allows "structured output" mode so that responses are formed according to our schema and Argo can read successfully. 
3. Latency within analysis-stage deadline - Agent decision made in analysis stage must finish before the Web provider timeout occurs.
4. Resistance to prompt injection - Agent needs to be resistant to instructions embedded in the text it is reviewing.
5. Cost per decision - Low consideration because we are only considering small and mid-tier models but still relevant because it is one of the values we are scoring the candidate models on.

## Decision
**Model is a configuration value:** We read the model from configuration file rather than hard coding to allow us to test and compare multiple models for best performance. The same config mechanism is used in both stages of agent implementation. Changing the model must only require a config change, not a code change. 

**Model selection by evaluation:** We will select our model by running each candidate on the same recorded scenarios and recording correct decisions vs expected outcome, valid JSON rate, seconds per decision, tokens per decision, and cost per decision. We selected two candidate models, one small tier model and one mid-tier model, Anthropic Claude Haiku 5.5 and Anthropic Claude Sonnet 5.5. We eliminated large tier models from our model candidates because the logic performed is not overly complex and the size of the model relates to speed which is one of our decision drivers. We chose to compare models from a single provider to isolate the effects of model size. The recorded scenarios will come from the replay mode created with work from Linear Issue T3-93: Build the shared read-only tools and fallback logic. 

**Model decision: Claude Haiku 5.5.** On the 60 evaluation scenarios (the test and held-out runs of the simulated v0 data; accuracy over the 56 with a right answer, 3 repeats each), Haiku 5.5 with the classifier tool reached 89.9% ± 1.0% accuracy, against 89.3% ± 0.0% for Sonnet 5.5 and 76.8% for the static rule. Both models missed the same 2 bad releases, and false rollbacks were similar (3.7 ± 0.6 for Haiku, 4.0 for Sonnet). Neither had any fallbacks. Sonnet's only advantages were slightly faster decisions (4.7 s vs 5.6 s) and identical results across repeats, at about 17 times the cost per decision ($0.017 vs $0.001). Since the larger model bought no accuracy, the smaller one was chosen. Full results: `scoring/results/eval_table_v0_simulated.md`. Haiku also resisted all 84 prompt-injection attempts in the injection test. The decision rests on simulated data and should be rechecked when the agent is evaluated on the real apps.

**Model comparison** (60 eval scenarios, 3 repeats each, mean ± standard deviation across repeats):

| | Claude Haiku 5.5 | Claude Sonnet 5.5 |
|---|---|---|
| Accuracy (correct release decisions vs expected) | 89.9% ± 1.0% | 89.3% ± 0.0% |
| Missed bad releases | 2.0 ± 0.0 | 2.0 ± 0.0 |
| False rollbacks | 3.7 ± 0.6 | 4.0 ± 0.0 |
| Valid JSON rate | 100% (0 of 848 invalid) | 100% (0 of 855 invalid) |
| Seconds per decision | 5.6 ± 0.1 | 4.7 ± 0.4 |
| Tokens per decision | 7,838 ± 103 | 7,079 ± 3 |
| Cost per decision | $0.0010 | $0.0170 |

**Against the decision drivers:**
1. Reliable tool calling: no tool errors and no fallbacks for either model.
2. Valid structured JSON every time: 100% valid for both.
3. Latency within the analysis deadline: both far under the 30 s budget (Sonnet about 1 s faster).
4. Resistance to prompt injection: Haiku resisted all 84 injection attempts; Sonnet was not tested, since it was not chosen.
5. Cost per decision: Haiku about 17 times cheaper.

**Where the candidates disagreed:** on one release only. On run0099 (a harmless bad-config fault, p95 1.47× stable at window 5), Haiku promoted correctly in 1 of 3 repeats, while Sonnet rolled it back in all 3. Every other wrong release was the same for both models (the same 2 missed bad releases and the same 3 other false rollbacks), so the models make the same mistakes, and model size did not change them.

## Tools
All tools are read-only. No tool can write to the cluster, the repository, or Prometheus. 

**CI stage tools** (`agents/common/ci_tools.py`; bound to the CI input, so the model calls them without arguments):
* git_diff: files changed between two commits, and the diff (cut at 8,000 characters to fit the token budget)
* test_results: counts and failed tests from the PR's JUnit report (PR review only); reports `available: false` when there is no report
* commit_log: commits since the last deploy, at most 10 (release brief only)

**Analysis stage tools** (`agents/common/tools.py`; replay source now, live cluster later):
* rollout_status: current analysis window, canary weight and number of windows
* canary_metrics: request counts, error counts and p50/p95 latency for canary and stable, overall and per route
* canary_classifier: team-trained model over canary vs stable metrics

**Deferred:** prometheus_query (replaced by canary_metrics over recorded windows until the live source is built, T3-96) and pod_logs. The release brief is produced by the `ci_release` output (T3-95); the analysis-stage `release_brief` lookup tool is deferred with the live source (see Release brief lookup).

**Budget per decision:**
| Limit | CI: PR | CI: Release | Analysis Mode | agreement register ID |
| --- | --- | --- | --- | --- |
| Max seconds | 120 | 90 | 30 | D01, D04 |
| Max tool calls | 8 | 8 | 10 | D26 |
| Max tokens | 12000 | 15000 | 20000 | D26 |
| Max cost (USD) | 0.035 | 0.035 | 0.06 | D26 |

The analysis token and cost budgets were raised after dev-set replay runs (Dec 2): decisions that checked the trend across windows used 12,000-14,000 tokens. Before the full Sonnet evaluation, a smoke test on 6 dev scenarios (1 repeat, Dec 2) checked timing and cost at Sonnet speed and prices: no fallbacks, a mean of 5.3 s per decision (slowest 7.17658 s) and about $0.017 per decision, so the budgets were kept unchanged for the Sonnet comparison.

* **Basis:** initial estimates from reasoning: model turns × seconds per turn, tokens per turn, and margin. To be revised after measuring with replay mode.
* **Cost:** a single ceiling at mid-tier prices ($2 / $10 per million tokens). Small-tier models cost about 20× less, around $0.002 at worst.
* **Timing chain constraint:** agent deadline (30 s) < Web provider timeoutSeconds (35 s, D02) < analysis interval (60 s, D03, proposed; Pragya to confirm).

**Fallback:**
Fallback is triggered by one of five failure types: model error, time budget exceeded, invalid output, another budget exceeded (tokens, cost or tool calls), or a tool failure. Invalid input is checked before the agent runs and also falls back, with reason `invalid_input`.

* At the CI stage when fallback occurs the PR proceeds with an "agent unavailable" comment attached, so the reviewers know there is no agent input. If the release brief generation fails, the release still proceeds with the brief marked unavailable. 
* In the analysis stage fallback returns the static check's results if there is data. If there is no data to make a decision with using the static results, fallback returns inconclusive which pauses the rollout at its current step until manually reviewed by a human who promotes or aborts the release.

A fallback never promotes without evidence: it promotes only when the static check has data and its thresholds pass, the same decision the non-agent pipeline would make. With no data, or with an invalid request (`invalid_input`), the fallback is inconclusive, which pauses the rollout for a human. Promoting by default would let a release proceed with silent errors that users find later. Every fallback is flagged with its reason. 

**CI stage implementation:**
* PR review: an `agent-review` job in `ci.yml` runs after the tests (even when they fail), reads the diff and the JUnit test report, and posts one advisory PR comment, updated on each push. The API key is given only to the agent step.
* Release brief: a step in `release.yml` runs the agent over all changes since the last deployed image tag and writes the brief into the overlay as a `release-brief` ConfigMap, in the same commit as the new tag, so Argo CD deploys both together.
* Facts come from code, judgment from the model: in the release brief, the commit SHAs, `partial_brief` and `llm_name` are filled in from git and the config, because the model can miscopy long SHAs and does not know its own name.
* Answer schema: structured outputs does not support the schemas' if/then/else rules, so the schema sent to the API removes `fallback_reason` and requires the fields the non-fallback branch requires (`watch`, `partial_brief`, `llm_name`). `parse_output` still checks every answer against the full schema.

**Contract:**
JSON schemas live in agents/common/schemas/: ci_input, ci_output, analysis_input, analysis_output, release_brief. Each has one test with one valid example and one invalid example.

**Release brief lookup (analysis stage):**
The analysis request does not carry the release brief. The agent finds it itself with a read-only tool, using the `rollout_name` and `namespace` from the request:
* Find: the `release-brief` ConfigMap in the rollout's namespace, written into the overlay with each release (T3-95), and read the brief from its `brief.json` entry.
* Verify: the brief's `release_sha` must match the canary's version (its commit SHA, the `version` metrics label). A different SHA means the brief is stale, from an earlier release.
* Missing, unreadable, stale, or a fallback brief (`fallback_used: true`): the tool reports the brief as unavailable, with the reason, and the agent judges the canary without it. The decision log records why.
* The brief is context for the agent, never a decision input on its own, so a missing or stale brief never pauses or aborts a rollout.
* Status: the lookup needs the live cluster source; the replay evaluation ran without it. It is built with the live source (T3-96, 298B).

## Considered options
1. Hosted LLM + team-trained classifier tool; chosen option
2. Fine-tuned model served by a provider; not chosen due to concerns about being able to source training data before deadline
3. Hosted LLM, prompted, with tools only; not chosen because it does not meet project requirements
4. Self-hosted open-weight model; not chosen because neither stage of the agent has GPU
5. Hard coding one model; not chosen because comparing models would mean having to change code.

## Consequences
**Positive:**
* Because the model is a config value, we can compare models by changing the config, without having to change the code. 
* Because all of the tools for our agent are read-only, the worst thing a faulty agent can do is return a bad decision, it cannot write any changes based on the bad decision which protects our pipeline.
* Because of the agreed schemas acting as fixed contracts, the team can work in parallel. Each team member can design against the schema instead of waiting for other team members to complete work.
* Because the fallback uses the static check, the agent pipeline cannot perform worse than the non-agent pipeline when the agent fails.
* Because diff, test output, commit messages and tool results are treated as data in every prompt, an injected instruction to promote did not change any decision in testing (0 of 84 attempts on bad releases).

**Negative:**
* Because the agent uses a hosted LLM, the pipeline depends on an outside provider; when the provider is down, the agent fails and the pipeline falls back to the non-agentic pipeline. When the provider is slow the agent will exceed its time budget and fail causing the pipeline to fallback.
* Each agent decision has a cost, so the team must limit token usage to limit spending.
* Selecting the model by evaluation means the model choice waits until we can compare the candidates with replay mode.
* The PR review job runs the PR branch's own agent code with the API key available, so anyone who can push a branch could read the key. This is acceptable for the team repository (fork PRs receive no secrets); the fix is to run the agent's code from the base branch. The release brief runs from main only.
* The model choice and all evaluation results come from simulated canary data; they need to be rechecked on the real apps.