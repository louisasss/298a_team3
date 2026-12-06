# ADR 003: Single tool-using agent
**Status:** Proposed; classifier approved, LLM shortlist agreed (Haiku 5.5 vs Sonnet 5.5, D25), final choice by replay evaluation (T3-107)
**Date:** 2026-11-03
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

## Tools
All tools are read-only. No tool can write to the cluster, the repository, or Prometheus. 

**CI stage tools:**
* git_diff, diff between commits
* test_results, test report from the CI test job

**Analysis stage tools:**
* prometheus_query, metrics via the Prometheus HTTP API
* rollout_status, Argo Rollout status
* pod_logs, canary pod logs
* canary_classifier, team-trained model over canary vs stable metrics
* release_brief, reads the release brief from the overlay's ConfigMap (see Release brief lookup; built with the live source, T3-96, 298B)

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

**Negative:**
* Because the agent uses a hosted LLM, the pipeline depends on an outside provider; when the provider is down, the agent fails and the pipeline falls back to the non-agentic pipeline. When the provider is slow the agent will exceed its time budget and fail causing the pipeline to fallback.
* Each agent decision has a cost, so the team must limit token usage to limit spending.
* Selecting the model by evaluation means the model choice waits until we can compare the candidates with replay mode.