import pytest

from baseline_breaker import outcome


def test_parse_with_latencies_computes_slowest_and_p99() -> None:
    latencies = [0.01 * i for i in range(1, 101)]
    parsed = outcome.parse({"loss": 12, "latencies_s": latencies, "requests": 100})
    assert parsed == outcome.Outcome(loss=12.0, slowest_s=1.0, p99_s=0.99, requests=100)


def test_parse_with_slowest_only_has_no_p99() -> None:
    parsed = outcome.parse({"loss": 3.5, "slowest_s": 0.2})
    assert parsed.slowest_s == 0.2
    assert parsed.p99_s is None
    assert parsed.requests is None


def test_parse_takes_the_worse_of_both_latency_sources() -> None:
    assert outcome.parse({"loss": 1, "latencies_s": [0.1], "slowest_s": 0.4}).slowest_s == 0.4


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([1, 2], "must return a mapping"),
        ({"loss": 1, "slowest_s": 0.1, "slowst": 2}, "unknown keys"),
        ({"slowest_s": 0.1}, "needs `loss`"),
        ({"loss": 1}, "latency is a gate"),
        ({"loss": "1", "slowest_s": 0.1}, "must be a number"),
        ({"loss": True, "slowest_s": 0.1}, "must be a number"),
        ({"loss": -1, "slowest_s": 0.1}, "finite number >= 0"),
        ({"loss": 1, "latencies_s": []}, "non-empty list"),
        ({"loss": 1, "latencies_s": "fast"}, "non-empty list"),
        ({"loss": 1, "latencies_s": [0.1, -0.2]}, "finite number >= 0"),
        ({"loss": 1, "slowest_s": 0.1, "requests": -1}, "integer >= 0"),
        ({"loss": 1, "slowest_s": 0.1, "requests": 1.5}, "integer >= 0"),
    ],
)
def test_parse_rejects_loudly(raw: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        outcome.parse(raw)


def test_failure_names_the_exception_and_is_trimmed() -> None:
    failed = outcome.failure(RuntimeError("x" * 1_000))
    assert failed.error.startswith("RuntimeError: x")
    assert len(failed.error) == outcome.ERROR_LIMIT


def test_to_json() -> None:
    assert outcome.to_json(outcome.Failure("boom")) == {"error": "boom"}
    assert outcome.to_json(outcome.Outcome(1.0, 0.2, None, 3)) == {
        "loss": 1.0,
        "slowest_s": 0.2,
        "p99_s": None,
        "requests": 3,
    }
