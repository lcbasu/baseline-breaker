"""Paired statistics for a candidate and a reference played on the same samples.

Everything here is pure and deterministic: the bootstrap takes an explicit seed, so the
same samples always give the same verdict.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence

# A relative improvement is clipped to this range so that one sample where the reference
# lost almost nothing cannot outweigh every other sample.
RELATIVE_FLOOR = -1.0
RELATIVE_CEILING = 1.0
PERCENT = 100.0
ROUNDING_DIGITS = 9


def relative_improvement(reference_loss: float, candidate_loss: float) -> float:
    """The share of the reference's loss the candidate avoids, clipped to [-1, 1].

    1 means the candidate lost nothing, 0 means it lost as much as the reference, and -1
    means it lost twice as much or more. When the reference lost nothing, a candidate that
    also lost nothing scores 0 and any other candidate scores -1.
    """
    for name, value in (("reference", reference_loss), ("candidate", candidate_loss)):
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{name} loss must be a finite number >= 0, got {value!r}")
    if reference_loss == 0:
        return 0.0 if candidate_loss == 0 else RELATIVE_FLOOR
    raw = (reference_loss - candidate_loss) / reference_loss
    return max(RELATIVE_FLOOR, min(RELATIVE_CEILING, raw))


def mean(values: Sequence[float]) -> float:
    """The arithmetic mean; raises on an empty sequence rather than inventing a value."""
    if not values:
        raise ValueError("mean of no values is undefined")
    return math.fsum(values) / len(values)


def percentile(values: Sequence[float], q: float) -> float:
    """The nearest-rank `q`th percentile, 0 < q <= 100. Always one of the values."""
    if not values:
        raise ValueError("percentile of no values is undefined")
    if not 0 < q <= PERCENT:
        raise ValueError(f"percentile q must be in (0, 100], got {q!r}")
    ordered = sorted(values)
    rank = math.ceil(q / PERCENT * len(ordered))
    return ordered[rank - 1]


def bootstrap_lower_bound(
    values: Sequence[float], confidence: float, resamples: int, seed: int
) -> float:
    """One-sided lower confidence bound of the mean, by the percentile bootstrap.

    With `confidence` 0.95 the true mean is above the returned value with roughly 95%
    confidence. The resampling is seeded, so the bound is reproducible.
    """
    if not values:
        raise ValueError("a confidence bound needs at least one value")
    if not 0 < confidence < 1:
        raise ValueError(f"confidence must be in (0, 1), got {confidence!r}")
    if resamples < 1:
        raise ValueError(f"resamples must be >= 1, got {resamples!r}")
    rng = random.Random(seed)  # noqa: S311 - reproducible resampling, not secrecy
    n = len(values)
    means = [mean(rng.choices(values, k=n)) for _ in range(resamples)]
    # Rounded so that 1 - 0.95 is exactly the 5th percentile, not 5.000000000000004.
    return percentile(means, round((1 - confidence) * PERCENT, ROUNDING_DIGITS))
