from failures import failure_type, group_releases


def make_record(result="promote", expected="promote", fallback_used=False, fallback_reason=None):
    """A minimal log record with only the fields failure_type looks at."""
    return {
        "result": result,
        "expected": expected,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
    }


# A healthy release that the agent promoted is a correct decision, not a failure.
def test_correct_promote_is_not_a_failure():
    assert failure_type(make_record()) is None


# Aborting a healthy release is a false rollback.
def test_label_false_rollback():
    assert failure_type(make_record(result="abort")) == "false_rollback"


# Promoting a faulty release is a missed bad release.
def test_missed_bad():
    assert failure_type(make_record(expected="abort")) == "missed_bad"


# A fallback counts as a failure even when the decision it fell back to was right,
# so the fallback check must come before the decision checks.
def test_fallback():
    record = make_record(result="abort", expected="abort", fallback_used=True, fallback_reason="budget_exceeded")
    assert failure_type(record) == "fallback_budget_exceeded"


# Borderline scenarios have no right answer, so no decision on them is a failure.
def test_borderline_not_failure():
    assert failure_type(make_record(result="abort", expected="borderline")) is None


# Pausing the rollout for a human is always a failure in replay, where every window has data.
def test_inconclusive():
    assert failure_type(make_record(result="inconclusive")) == "inconclusive"


# Records from different repeats stay in separate releases, and each release is sorted by window, so the last record is the one that decided the release.
def test_group_releases_splits_repeats_and_sorts_windows():
    records = [
        {"repeat": 1, "scenario_id": "run0001", "window": 1},
        {"repeat": 2, "scenario_id": "run0001", "window": 0},
        {"repeat": 1, "scenario_id": "run0001", "window": 0},
    ]
    releases = group_releases(records)
    assert len(releases) == 2
    assert [r["window"] for r in releases[(1, "run0001")]] == [0, 1]