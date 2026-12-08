# Failure scenarios

Each scenario creates a new candidate revision of the existing image with
set failure-injection values, runs it as a canary, and checks the observed
outcome against the expected one. The candidate revision is the release
under test for T3-86: the faults are environment-only by design, so no new
image is pushed. T3-87 uses this suite and verifies GitOps
push-to-final-state timing separately.

The suite runs against the local Kind cluster only. Each run restores the
baseline automatically: it undoes to the recorded healthy revision,
confirms the original revision is Healthy and serving 100% of traffic, and
re-enables both Argo CD auto-sync settings. Run outputs are saved to
`/tmp/t3-86-runs/<run-id>/`.

| Scenario | Error rate | Latency (ms) | Failing endpoint | Expected outcome |
| --- | --- | --- | --- | --- |
| Healthy release | 0 | 0 | - | Promote to 100% |
| Error spike | 0.5 | 0 | - | Abort |
| Latency regression | 0 | 1000 | - | Abort |
| Single failing endpoint | 1.0 | 0 | POST /shipments | Pause |
| Borderline result | 0.10 | 0 | - | Pause |

## Prerequisites

- Local Kind cluster is up with the app Healthy at 100%.
- `kubectl`, `jq`, and the `kubectl argo rollouts` plugin are installed.
- No load Job is running (`make load ACTION=stop` if one is).
- For the final verification run, apply the merged 1 CPU local overlay first.

## Running a scenario

```bash
make scenario-healthy
make scenario-error-spike
make scenario-latency-regression
make scenario-single-failing-endpoint
make scenario-borderline
```

## How the verdict is decided

Each run gets a unique ID, written as a `scenario-run-id` annotation on the
candidate pod template so the query window only contains the new cohort's
observations. The runner waits for this run's own Rollout and AnalysisRuns
and fails the command when the observed result differs from the expected
outcome:

- Promote: the rollout is Healthy and all AnalysisRuns are Successful.
- Abort: the rollout is Degraded and the expected gate Failed
  (`shipment-error-rate` for the error spike, `shipment-p95-latency` for
  the latency regression).
- Pause: the rollout is Paused and the expected metric has a numeric
  borderline measurement — error rate between 0.05 and 0.20, or p95
  latency between 0.25 s and 0.5 s. An empty measurement means missing
  traffic, which also pauses, and does not verify the scenario.
  Measurement values arrive as a JSON array string such as `"[0.12]"`;
  the runner strips the brackets to the bare number before checking
  the band, and `"[]"` still counts as missing data.

## Exit codes

- `0`: the observed outcome matched the expected outcome and the baseline
  was restored.
- `1`: the observed outcome differed, or the run itself failed.
- `2`: the baseline restore or cleanup failed. The verdict may have passed,
  but the cluster was not left in its original state.

## Cleanup

Cleanup runs on success, failure, or interruption. It restarts a fresh
load for the restore so the undo's canary has traffic from the start,
then undoes to the recorded healthy revision. It waits for the undo's
canary to show Progressing before judging a Degraded phase (the phase
right after an abort can still be the stale one), then waits up to
8 minutes for Healthy. If the restore canary pauses on a no-data gate
(Inconclusive), the runner promotes it automatically, up to 3 times;
it never promotes past a Failed or Degraded gate. The baseline is
verified by image and clean environment — the stable image must match
the recorded baseline image and the stable template must carry no
`FAILURE_*` variables — rather than by exact pod-template hash, because
the undo adds a `rollout-role` label that changes the hash even when
the template is otherwise identical. Finally it restores both Argo CD
auto-sync settings (app-local and root-app), forces a hard refresh on
both so the Synced poll reads fresh state, and confirms both
applications report Synced. A cleanup failure exits with code 2.

## Regression checks

`scripts/test-run-scenario.sh` runs the suite's regression checks live
against the Kind cluster (about 20 minutes for all four). Each check
asserts the runner's exit code and confirms the baseline is Healthy
afterwards:

- Unexpected outcome: the healthy scenario run with the expected outcome
  changed to abort must exit 1.
- No-data pause: the borderline scenario run with no traffic
  (`SKIP_LOAD=1`) must exit 1, because an empty measurement does not
  verify the scenario.
- Cleanup failure: a run with a simulated Argo restore failure
  (`FAIL_CLEANUP=1`) must exit 2. The check restores Argo itself
  afterwards from the runner's saved state.
- Back-to-back runs: the borderline scenario run twice in a row must pass
  both times with different run IDs.

Run all checks with `scripts/test-run-scenario.sh`, or one check by name,
for example `scripts/test-run-scenario.sh back-to-back`. `SKIP_LOAD` and
`FAIL_CLEANUP` are test-only and must not be set for real runs.