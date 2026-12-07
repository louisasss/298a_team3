# ParcelPost load and rollout validation

Run these commands from the repository root in a Bash shell with GNU Make, kubectl, and the Argo Rollouts plugin. The load generator runs as an opt-in Kubernetes Job. It reaches ParcelPost through Traefik with the `app.local` host, using `traefik.traefik.svc.cluster.local`. A GKE environment must already have the same in-cluster Traefik service and route. The Job creates and updates shipment rows, so use a disposable database or get approval for the shared cluster, namespace, rate, and duration.

## Smoke test

Use disposable Kind for the first run. Set up the cluster and platform with the root README, including Postgres access. For a manually driven rollout, use a disposable installation without an Argo CD Application actively reconciling the workload. Check the cluster context, confirm both the app and Traefik are ready, and verify that Prometheus scrapes the dedicated `app-metrics` Service.

```bash
CTX=kind-canary-pipeline
NS=default
kubectl --context "$CTX" -n traefik get svc traefik
kubectl --context "$CTX" -n "$NS" get svc app-stable app-canary app-metrics
make load ACTION=start LOAD_CONTEXT="$CTX" LOAD_NAMESPACE="$NS" RPS=5 DURATION=60s
kubectl --context "$CTX" -n "$NS" logs -f job/parcelpost-load
make load ACTION=stop LOAD_CONTEXT="$CTX" LOAD_NAMESPACE="$NS"
```

A passing smoke run has a successful readiness and metrics preflight, no dropped iterations, and at least 99% passing request checks. A second start is refused while the Job exists. Stop can be repeated, and a new run can start after stop. Collect logs before deleting the Job. Finished Jobs are retained for up to one hour.

## Full rollout

Use the integrated T3-80 and T3-82 manifests from current main. Deploy the app from current main or an integration checkout containing main, then run the load commands from the T3-83 checkout. Verify the deployed overlay renders an Argo Rollout named `app`, a weighted Traefik route, and the dedicated metrics Service. Select a distinct, published, healthy ParcelPost image. Allow time for the three manual pauses and the final promotion. This example gives the Job a 20-minute run window.

```bash
make load ACTION=start LOAD_CONTEXT="$CTX" LOAD_NAMESPACE="$NS" RPS=5 DURATION=20m
kubectl argo rollouts --context "$CTX" -n "$NS" get rollout app --watch
```

Once Prometheus shows steady traffic, change the Rollout image from a second terminal using the same context and namespace. Set `CANDIDATE_IMAGE` to the published image before running the command.

```bash
kubectl argo rollouts --context "$CTX" -n "$NS" set image app "app=${CANDIDATE_IMAGE:?Set a published ParcelPost image}"
kubectl argo rollouts --context "$CTX" -n "$NS" promote app
```

Run the promotion command once at each confirmed pause (10%, 25%, and 50%). Record the UTC timestamps of the image change, each pause and promotion, and the final healthy state. Keep load running until after the final promotion. For the final k6 summary, let the Job finish, then save its logs before stopping it.

Examine the following PromQL expressions over the entire recorded interval, including a baseline before the image change and a period after promotion. Evaluate every 15 seconds, matching the ServiceMonitor interval. Check the original scrape timestamps and coverage as well, since a query can reuse recent samples.

```promql
sum(rate(http_requests_total{namespace="default",service="app-metrics"}[1m]))
sum(rate(http_requests_total{namespace="default",service="app-metrics",route=~"/shipments.*",status=~"2.."}[1m]))
sum(up{namespace="default",service="app-metrics"})
```

Use the run namespace in place of `default` if needed. Require positive aggregate request and successful shipment traffic throughout the observed rollout, and investigate zero rates, missing samples, or scrape failures. Compare the graphs with the rollout timestamps and k6 summary. Prometheus samples verify continuity at scrape resolution. A one-minute rate can smooth over shorter gaps, so report that limit.

Record the context, namespace, initial and candidate images, RPS, duration, rollout timeline, k6 summary, and Prometheus graph or query export.

## Completed Kind validation

The 60-second smoke run at `RPS=5` completed 300 iterations with 302 of 302 checks passing, zero dropped iterations, and zero HTTP failures.

The full manual rollout at `RPS=5` moved from image `448851ff1afbcdaef13c5d8cb3d732114163fd92` to `ef50d1b87e04b29b2b02a4585ceca0593381719c`. It reached 25% at 01:55:50 UTC, 50% at 01:57:06 UTC, and Healthy at 01:57:23 UTC on December 7, 2026.

Both the overall request rate and successful shipment request rate were positive at all 23 Prometheus evaluation points from 01:52:00 to 01:57:30 UTC. The Job was stopped after promotion, before its planned 20-minute run ended. The last saved progress line showed 1,880 completed iterations and zero interrupted iterations.

The reviewer repeated the full rollout twice and reported steady traffic with no 5xx responses. Those runs reported 21 and 4 dropped k6 iterations, respectively. See [PR #47](https://github.com/louisasss/298a_team3/pull/47) for the graphs and review notes.
