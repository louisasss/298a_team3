# Canary rollout operations

Argo Rollouts checks the canary's shipment error rate at 10%, 25%, and
50% traffic and checks shipment p95 latency in the background. A healthy
release reaches 100% automatically. See [Canary analysis](analysis.md)
for thresholds, timing, and the required sample size.

## Inspect the rollout

Set the context and namespace explicitly for the target installation.

```bash
kubectl argo rollouts --context "$CTX" -n "$NS" get rollout app
kubectl --context "$CTX" -n "$NS" get analysisruns   --sort-by=.metadata.creationTimestamp
kubectl --context "$CTX" -n "$NS" describe analysisrun "$RUN"
```

Check the step, weight, stable and candidate hashes, pod readiness, and the
latest AnalysisRun measurements. Allow a healthy analysis to finish.

## Respond to a pause or abort

An Inconclusive measurement pauses progression. Check whether the
measurement was between the thresholds or whether the query returned
insufficient data. Verify traffic, Prometheus scrape coverage, and the
candidate hash. Inspect provider errors separately. Capture the current
Rollout and AnalysisRun before taking action.

- To proceed after a deliberate operator decision backed by healthy
  candidate evidence, use `kubectl argo rollouts --context "$CTX" -n "$NS" promote app`.
  Record the decision and check the next step.
- If the candidate is unhealthy or there is insufficient evidence to
  continue, use `kubectl argo rollouts --context "$CTX" -n "$NS" abort app`.
- If an analysis already aborted the release, verify the AnalysisRun
  reason, zero canary weight in the Traefik route, and the stable service
  and its ready pods. An aborted rollout can remain Degraded until the
  desired version is restored.

For an Argo CD-managed installation, restore the known-good image in the
Git overlay, sync it, and verify the Rollout returns to Healthy. On a
disposable directly managed installation, use
`kubectl argo rollouts --context "$CTX" -n "$NS" undo app --to-revision="$STABLE_REVISION"`
with the recorded healthy revision, then verify the stable image and
traffic.
