from live_source import LiveSource, PrometheusUnavailable, has_samples
from static_check import static_decision
from tools import make_tools

ROUTE_COUNTS = {
    "requests": {"POST /shipments": 30, "GET /shipments/{shipment_id}": 70},
    "errors": {"POST /shipments": 6},
}


def fake_prometheus(queries):
    """A stand-in for Prometheus: answers by query type and records every query it was asked."""

    def query(promql):
        queries.append(promql)
        if promql.startswith("histogram_quantile(0.95"):
            return [{"metric": {}, "value": [0, "0.3"]}]
        if promql.startswith("histogram_quantile(0.5"):
            return [{"metric": {}, "value": [0, "NaN"]}]
        counts = ROUTE_COUNTS["errors"] if 'status=~"5.."' in promql else ROUTE_COUNTS["requests"]
        return [
            {"metric": {"method": route.split(" ")[0], "route": route.split(" ")[1]}, "value": [0, str(count + 0.4)]}
            for route, count in counts.items()
        ]

    return query


def make_source(queries, current_window=2):
    return LiveSource("http://prom:9090", "canaryhash", "stablehash", weight=25,
                      current_window=current_window, query=fake_prometheus(queries))


# A live window has the same shape as a replay window: totals, latency in ms, and req::/err:: per route.
def test_window_has_replay_shape():
    window = make_source([]).window_metrics(2)
    assert window["window"] == 2 and window["weight"] == 25
    canary = window["canary"]
    assert canary["requests"] == 100 and canary["errors"] == 6
    assert canary["req::POST /shipments"] == 30 and canary["err::POST /shipments"] == 6
    assert canary["err::GET /shipments/{shipment_id}"] == 0
    assert canary["p95_ms"] == 300.0
    assert canary["p50_ms"] is None  # NaN from Prometheus becomes None, so the JSON stays valid


# Canary and stable are queried by their own pod hash; earlier windows are shifted back with offset.
def test_queries_select_pods_and_offset():
    queries = []
    make_source(queries).window_metrics(1)
    assert any('pod=~"app-canaryhash-.*"' in q for q in queries)
    assert any('pod=~"app-stablehash-.*"' in q for q in queries)
    assert all("offset 120s" in q for q in queries)
    queries.clear()
    make_source(queries).window_metrics(2)
    assert not any("offset" in q for q in queries)


# Like replay, only the current and earlier windows exist.
def test_future_window_is_refused():
    source = make_source([])
    try:
        source.window_metrics(3)
    except ValueError:
        return
    raise AssertionError("a future window should be refused")


# The analysis tools and the static rule work unchanged on the live source.
def test_tools_and_static_rule_accept_live_source():
    source = make_source([])
    tools = make_tools(source, include_classifier=False)
    assert tools["rollout_status"]()["current_window"] == 2
    assert tools["canary_metrics"](2)["canary"]["requests"] == 100
    assert static_decision(source) in ("promote", "abort")


# Each window is fetched once, so the static rule, agent and classifier read the same numbers.
def test_window_is_fetched_once():
    queries = []
    source = make_source(queries)
    first = source.window_metrics(2)
    count = len(queries)
    assert source.window_metrics(2) is first
    assert len(queries) == count


# A window where either version served no shipment requests has nothing to judge.
def test_has_samples():
    window = make_source([]).window_metrics(2)
    assert has_samples(window)
    window = {**window, "stable": {**window["stable"], "requests": 0}}
    assert not has_samples(window)


# An unreachable Prometheus (port-forward not running) raises a clear error instead of a raw traceback.
def test_unreachable_prometheus():
    source = LiveSource("http://127.0.0.1:9", "c", "s", weight=10, current_window=0)
    try:
        source.window_metrics(0)
    except PrometheusUnavailable as error:
        assert "cannot reach Prometheus" in str(error)
        return
    raise AssertionError("an unreachable Prometheus should raise PrometheusUnavailable")