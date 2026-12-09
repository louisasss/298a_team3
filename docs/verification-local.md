# Local rollout verification

The [ParcelPost rollout dashboard](../platform/dashboards/parcelpost-rollout.json)
is provisioned when `make platform-up` installs Grafana. Forward the service
with `kubectl -n monitoring port-forward svc/kube-prometheus-stack-grafana 3000:80`,
then open [ParcelPost rollout](http://localhost:3000/d/parcelpost-rollout) and
select the application namespace. Use the same cluster context for Grafana
and for the scenario runs.

The dashboard shows shipment 5xx rate, shipment p95, observed traffic split,
and Rollout phase transitions. It identifies stable and canary series using
the ReplicaSet hashes reported by Argo Rollouts. Traffic split comes from
scraped request counts over a two-minute window. It can lag a routing change.
The phase history has Prometheus scrape resolution.

## Dashboard provisioning

On a fresh Kind cluster, the existing platform bootstrap installed the
dashboard with kube-prometheus-stack 92.14.1. Grafana's dashboard API
returned UID `parcelpost-rollout`, marked it provisioned, and listed
all four panels. No manual import was used.

## Scenario verification

The two-run matrix is pending integration of the T3-86 scenario suite.
Use the [scenario suite PR](https://github.com/louisasss/298a_team3/pull/51)
to track that dependency. The [static gate calibration](analysis.md) records
the earlier Kind results.

The current scenario runner patches the Rollout directly. Use those runs
for scenario behavior and deploy-to-rollback timing. Measure
push-to-final-state separately through the release workflow and Argo CD,
using the source SHA, workflow image tag, Argo CD sync timestamp, and the
resulting Rollout revision. Restore the exact healthy pod template and
confirm it is Healthy between trials. Use a fresh candidate template
for repeats so the analysis window cannot reuse the previous trial's
observations.

For each of the two runs per scenario, record the source SHA and image tag,
push timestamp, Rollout revision and cohort hashes, the AnalysisRun names and
their measurement timestamps and values, and the final Rollout state and
timestamp. For a push-driven run, compute push-to-final-state time from
the push and final-state timestamps. For an
automatic abort, measure from the bad candidate deployment to the point
when canary routing returns to zero and the stable service is ready. Use UTC
for all timestamps.

Save a dashboard screenshot covering the rollout window. Record the expected
and observed outcomes for healthy, error spike, latency regression, single
failing endpoint, and borderline. Link any discrepancy to its issue and
record the rerun after the fix before starting cloud verification.
