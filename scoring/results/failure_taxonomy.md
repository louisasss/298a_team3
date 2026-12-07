# Failure taxonomy (v0 simulated eval set)
**Author:** Louisa Stumpf  
**Date:** 2026-12-07  
**Linear:** T3-98  

Source: `scoring/results/failures.csv` (56 failed releases from 3 agent configurations × 3 repeats; labels in `scoring/failure_labels.csv`). A release counts once, by its final decision.

## Categories

| Category | Type | Scenarios | Releases | Static also wrong? |
|---|---|---|---|---|
| Fault below policy threshold | missed bad | run0103, run0105 | 18 | yes |
| Warm-up mistaken for fault | false rollback | run0097, run0140 | 11 | no |
| Model stricter than policy | false rollback | run0067, run0099 | 9 | no |
| Policy threshold too strict | false rollback | run0006 | 9 | no |
| Small-sample noise | false rollback | run0170 | 9 | yes |
| **Total** | | 8 | **56** | |

## Top 3 causes and fixes

1. **Fault below policy threshold.** The model follows the policy correctly, but the medium fault stays just under the threshold (run0103, run0105: p95 1.38x and 1.43x vs the 1.5x line), so every agent configuration misses it, and so do the classifier and the static rule. In run0105 the model also notices the rising trend but defers to "the next window" at the final window, so the release goes to full rollout. 

    *Fix:* a persistent-gap rule for steady sub-threshold gaps (run0103), and telling the model which window is final (run0105).

- **Warm-up without the classifier.** At window 0 the model alone is too strict: in run0140 only the no-classifier runs aborted, and the classifier runs promoted the same window. The no-classifier configuration had more false rollbacks overall (5.0 vs 3.7 per run), so the agent should not run without the classifier. (run0097 failed in every configuration, so the warm-up allowance itself also needs fixing.) 

    *Fix:* loosen the warm-up allowance, or require a warm-up gap to persist past window 0.

3. **Model stricter than policy.** The model aborts releases that never cross a line (run0067, run0099: p95 1.1-1.35x and 1.47x vs the 1.5x line). In run0067 it aborted because of one route (POST /shipments). In run0099 it aborted because p95 was "near the 1.5x limit" after a sudden jump from window 4 to window 5, overriding the classifier's healthy verdict (0.11). The static rule was correct on both.

    *Fix:* tell the model the lines are hard limits and that near-misses or single-route spikes alone aren't grounds to abort, or give it an explicit route-level rule if one is wanted.


## When not to use the agent

- **Low-traffic windows.** When a canary has served only a few hundred requests, a handful of errors decides the rate (run0170: 5 errors in 342 requests). Require a minimum sample before the error line applies, or let the static rule decide those windows.
- **Warm-up without the classifier.** At window 0 the model alone is too strict (run0097, run0140). The no-classifier configuration had more false rollbacks overall (5.0 vs 3.7 per run), so the agent should not run without the classifier.
- **Faults that sit just under the lines.** The agent adds nothing over the static rule for faults below every threshold (run0103, run0105); catching them needs a policy change (persistent-gap rule), not a different judge.
- **As the only gate before full rollout.** The model can defer at the final window (run0105); until it knows which window is last, keep a human or static check on the final promotion.

## Caveats

- Data is simulated (v0); results may change on cluster-generated runs (298B).
- Fixes are proposals only: the prompt, budgets and code were not changed based on eval-set results.
- Sonnet was run only with the classifier, so the no-classifier comparison is Haiku-only.
- `wrong_windows` marks every window of a bad release as wrong, including windows before the fault started (onset mid); for those releases read it as "windows promoted".
- The prompt-injection test's only misses (run0103, run0105, in every repeat) are the same below-threshold faults missed without injection; no decision was flipped by the injected note.