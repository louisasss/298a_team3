"""Live canary metrics from Prometheus, in the same shape as a replay window (T3-96 proof of concept)."""
import json
import math
import urllib.parse
import urllib.request

SHIPMENT_ROUTES = '/shipments.*'  # the routes the replay data and the AnalysisTemplates judge


class LiveSource:
    """Serves the canary's recent windows from Prometheus, with the same two methods as ReplaySource.

    Window w covers window_seconds of data, ending (current_window - w) windows before now.
    """

    def __init__(self, prometheus_url, canary_hash, stable_hash, weight, current_window, window_seconds=120, query=None):
        self.prometheus_url = prometheus_url.rstrip("/")
        self.hashes = {"canary": canary_hash, "stable": stable_hash}
        self.weight = weight
        self.current_window = current_window
        self.window_seconds = window_seconds
        self.query = query or self._query  # tests pass a fake query function

    def _query(self, promql):
        url = f"{self.prometheus_url}/api/v1/query?" + urllib.parse.urlencode({"query": promql})
        with urllib.request.urlopen(url, timeout=10) as response:
            body = json.load(response)
        if body.get("status") != "success":
            raise RuntimeError(f"Prometheus query failed: {body}")
        return body["data"]["result"]

    def rollout_status(self):
        return {"current_window": self.current_window, "canary_weight": self.weight, "source": "live"}

    def window_metrics(self, window):
        if window > self.current_window:
            raise ValueError(f"window {window} is in the future (current window is {self.current_window})")
        if window < 0:
            raise ValueError(f"no window {window} in this rollout")
        offset = (self.current_window - window) * self.window_seconds
        return {
            "window": window,
            "weight": self.weight,
            "canary": self._version_metrics(self.hashes["canary"], offset),
            "stable": self._version_metrics(self.hashes["stable"], offset),
        }

    def _version_metrics(self, pod_hash, offset):
        """Requests, errors and p50/p95 latency (ms) for one version, overall and per route."""
        selector = f'service="app-metrics", pod=~"app-{pod_hash}-.*", route=~"{SHIPMENT_ROUTES}"'
        rng = f"[{self.window_seconds}s]" + (f" offset {offset}s" if offset else "")
        requests = self._by_route(f"sum by (method, route) (increase(http_requests_total{{{selector}}}{rng}))")
        errors = self._by_route(f'sum by (method, route) (increase(http_requests_total{{{selector}, status=~"5.."}}{rng}))')

        metrics = {
            "requests": sum(requests.values()),
            "errors": sum(errors.values()),
            "p50_ms": self._latency_ms(0.50, selector, rng),
            "p95_ms": self._latency_ms(0.95, selector, rng),
        }
        for route, count in requests.items():
            metrics[f"req::{route}"] = count
            metrics[f"err::{route}"] = errors.get(route, 0)
        return metrics

    def _by_route(self, promql):
        """{"METHOD /route": rounded count} from a query grouped by method and route."""
        counts = {}
        for series in self.query(promql):
            label = f"{series['metric']['method']} {series['metric']['route']}"
            counts[label] = round(float(series["value"][1]))
        return counts

    def _latency_ms(self, quantile, selector, rng):
        promql = f"histogram_quantile({quantile}, sum by (le) (rate(http_request_duration_seconds_bucket{{{selector}}}{rng})))"
        result = self.query(promql)
        if not result:
            return None
        seconds = float(result[0]["value"][1])
        return None if math.isnan(seconds) else seconds * 1000