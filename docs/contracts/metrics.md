# Metrics Contract — ParcelPost /metrics

- Subject: the GET /metrics endpoint of the ParcelPost app (Prometheus text format)
- Consumer: T3-68 (implementation)
- Ratifiers: Pragya (analysis), Louisa (agent side)
- Status: Ratified — app-emitted metrics match main; scrape-attached label pending (298B)

## 1. The metrics

### 1.1 Request counter — http_requests_total
Labels: method, route, status, version.
Counts every HTTP request the app serves. status is the numeric code as a
string ("200", "404", "500" — queries group errors with status=~"5..").

### 1.2 Latency histogram — http_request_duration_seconds
Labels: method, route, version (plus le, added by the histogram itself).
Records each request's duration in seconds into buckets.
Bucket edges: 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0
(+Inf is automatic).

### 1.3 Build info — parcelpost_build_info
Labels: version. Value is always 1; the label carries the identity.
version is the build's version string — the commit SHA for CI-built
images — and is the same string that /version reports (T3-69).

## 2. Label rules
- route is always the route template (e.g. /shipments/{shipment_id}),
  never the raw request path. route="unmatched" is used for requests
  that match no route template.
- No label value may be unbounded: no shipment ids, no tracking codes,
  no error messages. A label is allowed only if all its possible values
  can be listed in advance.
- The app-emitted label sets in section 1 are complete.
- One scrape-attached label is also part of this contract:
  pod_template_hash, copied by the platform from the pod label
  rollouts-pod-template-hash at scrape time. It is not emitted by the
  app.
- Adding a label is a change to this contract.

## 3. Version identity and the per-version split
The app stamps its own version label on all three families (the app
knows its version; T3-69 gives it the string). version is the commit
SHA for CI-built images and is kept for traceability and deployable
identity.

The stable/canary split uses pod_template_hash. Argo Rollouts sets the
pod label rollouts-pod-template-hash; the platform copies it onto
scraped series as pod_template_hash at scrape time through the
ServiceMonitor, not through app code. The hash distinguishes pod
template revisions, including config-only canaries with the same image
SHA; consumers map the hash to stable or canary from Rollout status.

## 4. The decision queries this contract must support
Note: until the pod_template_hash relabeling lands, these queries
group by version as a fallback; the split then uses version instead
of pod_template_hash.

Error rate per version (window shown is illustrative; the
AnalysisTemplates set the real window):

    sum by (version) (rate(http_requests_total{status=~"5.."}[2m]))
    /
    sum by (version) (rate(http_requests_total[2m]))

p95 latency per version:

    histogram_quantile(0.95, sum by (version, le) (rate(http_request_duration_seconds_bucket[2m])))

Traffic per version is the first query's denominator pattern without
the division. The classifier's features (error rate, latency, traffic,
per version) are these same quantities.

An empty or NaN result means insufficient data, not healthy.

## 5. Out of scope
Thresholds are not part of this contract; they belong to the
AnalysisTemplates. How the endpoint is implemented (library or
hand-wired) is T3-68's choice, with one constraint: the emitted
metric names, labels, and semantics must match this contract exactly.

## 6. Changes
After ratification, changes to this contract are made by a PR amending
this file, approved by the same ratifiers.