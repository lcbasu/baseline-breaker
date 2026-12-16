import math

import pytest

from baseline_breaker import stats


@pytest.mark.parametrize(
    ("reference", "candidate", "expected"),
    [
        (100, 50, 0.5),
        (100, 100, 0.0),
        (100, 0, 1.0),
        (100, 150, -0.5),
        (100, 400, -1.0),  # clipped: four times the loss counts as twice
        (0, 0, 0.0),
        (0, 1, -1.0),
    ],
)
def test_relative_improvement(reference: float, candidate: float, expected: float) -> None:
    assert stats.relative_improvement(reference, candidate) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("reference", "candidate"), [(-1, 0), (0, -1), (math.nan, 1), (1, math.inf)]
)
def test_relative_improvement_rejects_impossible_losses(reference: float, candidate: float) -> None:
    with pytest.raises(ValueError, match="finite number >= 0"):
        stats.relative_improvement(reference, candidate)


def test_mean() -> None:
    assert stats.mean([1.0, 2.0, 3.0]) == 2.0
    with pytest.raises(ValueError, match="undefined"):
        stats.mean([])


def test_percentile_is_nearest_rank() -> None:
    values = [float(v) for v in range(1, 101)]
    assert stats.percentile(values, 99) == 99.0
    assert stats.percentile(values, 100) == 100.0
    assert stats.percentile(values, 5) == 5.0
    assert stats.percentile([7.0], 50) == 7.0


@pytest.mark.parametrize("q", [0, -1, 100.5])
def test_percentile_rejects_bad_q(q: float) -> None:
    with pytest.raises(ValueError, match=r"\(0, 100\]"):
        stats.percentile([1.0], q)


def test_percentile_rejects_empty() -> None:
    with pytest.raises(ValueError, match="undefined"):
        stats.percentile([], 50)


def test_bootstrap_is_reproducible_and_below_the_mean() -> None:
    values = [0.1, 0.2, 0.15, 0.3, -0.05, 0.25, 0.2, 0.1]
    first = stats.bootstrap_lower_bound(values, 0.95, 2_000, seed=1)
    again = stats.bootstrap_lower_bound(values, 0.95, 2_000, seed=1)
    assert first == again
    assert first < stats.mean(values)
    assert first > 0  # every value but one is positive


def test_bootstrap_of_a_constant_is_the_constant() -> None:
    assert stats.bootstrap_lower_bound([0.2] * 8, 0.95, 500, seed=3) == pytest.approx(0.2)


@pytest.mark.parametrize(
    ("values", "confidence", "resamples", "message"),
    [
        ([], 0.95, 10, "at least one"),
        ([1.0], 1.0, 10, "confidence"),
        ([1.0], 0.0, 10, "confidence"),
        ([1.0], 0.95, 0, "resamples"),
    ],
)
def test_bootstrap_rejects_bad_input(
    values: list[float], confidence: float, resamples: int, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        stats.bootstrap_lower_bound(values, confidence, resamples, seed=0)
