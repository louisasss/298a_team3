# Canary analysis

Both gates query the deployed candidate by the Rollout's latest pod template
hash on the dedicated app-metrics Service. The shipment route filter includes
the collection, shipment detail, and status update routes. Prometheus scrapes
every 15 seconds.

## Starting settings for Kind

These values are initial calibration settings for the 5 RPS T3-83 workload.
Record live measurements before treating them as validated defaults.

| Setting | Value | Rationale |
| --- | --- | --- |
| Query window | 2 minutes | Smooths individual scrapes while keeping the window short enough to respond during a rollout. |
| Minimum volume | 10 estimated shipment requests per metric window | Avoids decisions on a handful of requests and starts from the minimum used in the T3-84 Kind run. |
| Error rate pass | At most 5% 5xx | Retains the passing cutoff used for the healthy T3-84 run. |
| Error rate fail | At least 20% 5xx | Leaves room above the pass cutoff for an inconclusive decision at low canary traffic. |
| Error rate schedule | One check at each of 10%, 25%, and 50%, after 60 seconds | Gives the candidate several scrapes and time to build a request sample. |
| Latency pass | p95 at most 250 ms | Uses a histogram bucket boundary and allows headroom for healthy shipment requests. |
| Latency fail | p95 at least 500 ms | Uses the next bucket boundary and allows a clear failure test with a roughly one-second injected delay. |
| Latency schedule | First check 75 seconds after entering the 10% inline gate, then every 60 seconds | Places the first background check after the initial inline check while continuing to monitor between later gates. |
| Failure and inconclusive limits | Zero for both metrics | A single failure aborts the rollout, and a single inconclusive result pauses it. |

The error-rate query divides canary 5xx requests by all canary shipment
requests. It fills in zero for an absent 5xx series when the request minimum
is met. The latency query applies histogram_quantile to the summed canary
histogram bucket rates and returns p95 in seconds. It checks the observation
count independently.

An empty result, a NaN, or a value strictly between the corresponding pass
and fail cutoffs produces Inconclusive and pauses the rollout. Prometheus
provider errors are recorded separately from valid queries with insufficient
traffic.

## Kind calibration

Use the existing Kind cluster with a healthy baseline and manual control
of the Rollout. Keep the 5 RPS Job running throughout each loaded case.
Apply the fault environment variables only to the candidate pod template.
Capture the candidate hash, measured metric, AnalysisRun timestamps and phase,
and final Rollout status before resetting to the recorded healthy revision.

| Case | Candidate settings | Evidence to capture |
| --- | --- | --- |
| Healthy baseline | Fault settings unset | Inline gates pass, background p95 is in the pass band, and the rollout reaches 100%. |
| Latency-only fault | Start with FAILURE_LATENCY_MS=1000, error rate unset, and target unset to affect all shipment routes | The first inline error gate passes. The background p95 is at least 500 ms and aborts while a later inline gate is still pending. |
| No traffic | Fault settings unset, load Job stopped | The new candidate's first analysis has no usable sample and the rollout pauses. |
| Borderline error rate | Start with FAILURE_ERROR_RATE=0.10, latency and target unset | The measured error rate is greater than 5% and below 20%, and the rollout pauses. Allow the pause to occur at any inline gate. |

Compare against the measured rate rather than the configured injection
probability. At 10% weight, 5 RPS gives roughly 30 canary requests per minute
before route filtering, so a few requests can change the measured band.
For T3-86's single-endpoint case, confirm that the selected route receives
enough traffic for its fault to cross the aggregate gate. The smoke test's
healthy-response threshold is separate from the outcome expected under fault
injection.


### Observed Kind results

The stable-only two-minute run at 5 RPS passed 71.72% of scenario checks
with 21 dropped iterations and 5 s end-to-end k6 p95 at a 250m app CPU
limit. At 1 CPU, the same workload passed 100% of checks with zero drops and
65.51 ms k6 p95. Revisions 17, 18, and 20 used 1 CPU for both cohorts in Kind.
The CPU adjustment was applied to the test cluster.

The integrated 250m check used candidate `6447898555` and stable
`56d89cb4dd`. At 5 RPS the 60-second smoke test passed all 303 checks
with zero drops. In revision 23 the first inline AnalysisRun
`app-6447898555-23-1` succeeded at 18:34:10 UTC on December 7, 2026,
with 0% 5xx. The background AnalysisRun `app-6447898555-23` failed
at 18:34:25 UTC with 737.5 ms shipment p95 and the rollout aborted.
Over the two minutes ending at the abort, the stable and candidate app
containers were throttled in 75.8% and 47.0% of CPU scheduling periods,
respectively. The local overlay raises the app CPU limit to 1 CPU and the
base stays at 250m. The gate thresholds are the same in both runs.

### Integrated Kind verification at 1 CPU

Run configuration: `ca895c6` in context `kind-canary-pipeline`,
namespace `default`.

The app requests were 50m CPU and 64Mi memory with limits of 1 CPU and
128Mi memory per cohort. The k6 Job requested 50m CPU and 64Mi memory
with limits of 500m CPU and 256Mi memory. Its 60-second stable-only smoke
run at 5 iterations per second passed all 303 checks with zero drops
and 91.15 ms end-to-end p95.

On December 7, 2026, revision 26 started at 18:57:17 UTC and reached
Healthy at 19:00:33 UTC without manual promotion. The inline runs
`app-b87b756c7-26-1`, `app-b87b756c7-26-3`, and
`app-b87b756c7-26-5` each measured 0% errors at 18:58:33, 18:59:33,
and 19:00:33 UTC. The background run `app-b87b756c7-26` measured
170.0 ms and 95.5 ms at 18:58:48 and 18:59:48 UTC.

During the 10% gate, `sum by (pod_template_hash, version) (rate(http_requests_total{service="app-metrics"}[2m]))`
returned separate series for stable `5655c68b67` (version
`ef50d1b87e04b29b2b02a4585ceca0593381719c`) and candidate
`b87b756c7` (version `7294f04aea2db714508dabb57aa3576cbf29b194`).
The candidate then became stable. Overall request rate and successful
shipment request rate were positive at all 14 sampled points during
the rollout using a one-minute rate and a 15-second evaluation step.

| Case | Candidate | AnalysisRun evidence (UTC, December 7, 2026) | Result |
| --- | --- | --- | --- |
| Error spike | `58d5b98484` | `app-58d5b98484-28-1` failed at 19:02:07 with 100% shipment 5xx. | Automatic abort. Stable `5655c68b67` received 100% of traffic. |
| Latency only | `54d96b4bcf` | `app-54d96b4bcf-31-1` passed with 0% 5xx at 19:04:48. Background `app-54d96b4bcf-31` failed with 2.425 s p95 at 19:05:03. The next inline run had no measurements. | Automatic abort between gates. Stable `5655c68b67` received 100% of traffic. |
| Borderline error rate | `7d7ffc5885` | `app-7d7ffc5885-33-1` passed with 0% 5xx at 19:06:45. `app-7d7ffc5885-33-3` measured 6.09% at 19:07:45 and became Inconclusive. | Paused at 25%. |
| No traffic | `646fc5ff7c` | With the k6 Job stopped, `app-646fc5ff7c-35-1` returned an empty result at 19:09:05 and became Inconclusive. | Paused at 10%. |

The stable pod restarted once during the fault sequence and was Ready
at the borderline snapshot. After the final case, the recorded baseline
template was restored and the Rollout returned to Healthy.

### Earlier Kind calibration

| Revision | Scenario | Observation |
| --- | --- | --- |
| 8 | No traffic | The empty inline measurement was Inconclusive and paused the rollout at 10%. |
| 10 | 1000 ms latency injection | The inline error rate was 0%, background p95 was 2.425 s, and the controller aborted before the next inline gate measured. The stable pod restarted during warm-up and was ready at the final snapshot. |
| 17 | Healthy, 5 RPS, 1 CPU | All three inline checks measured 0% errors. Background p95 measured 82.8 ms and 81.0 ms. The candidate reached 100% automatically. |
| 18 | 0.10 error injection, 5 RPS, 1 CPU | The inline check measured 12.55% errors and paused at 10% as Inconclusive. Background p95 measurements ranged from 67.5 to 83.3 ms. |
| 20 | Repeat with 0.10 error injection, 5 RPS, 1 CPU | The first inline check measured 0% and passed. The second measured 8.00% and became Inconclusive at the 25% gate. |

For T3-86, use the numeric metric and AnalysisRun phase to confirm the
borderline result. Both trials reached the inconclusive band with the same
injection setting, at different gates. An empty measurement indicates
insufficient traffic and does not verify this scenario.

Save the analysis and rollout outputs before undoing to the recorded healthy
revision. After the undo, confirm that the original stable ReplicaSet is
ready. Use a fresh candidate pod-template annotation on repeated trials so
the query window only contains observations from the new cohort.
