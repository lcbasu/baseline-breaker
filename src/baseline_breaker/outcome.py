"""What one play of a simulator against one service produced.

An adapter returns a plain mapping. It is parsed here, strictly: an unknown key is far
more likely a typo that would silently drop a latency than a harmless extra.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from baseline_breaker import stats

LOSS = "loss"
LATENCIES = "latencies_s"
SLOWEST = "slowest_s"
REQUESTS = "requests"
KNOWN_KEYS = frozenset({LOSS, LATENCIES, SLOWEST, REQUESTS})
P99 = 99.0
# An error message is kept short: it goes into a verdict file and a room message.
ERROR_LIMIT = 300


@dataclass(frozen=True)
class Outcome:
    """A completed play: the loss the simulator counted and how fast the service answered."""

    loss: float
    slowest_s: float
    p99_s: float | None
    requests: int | None


@dataclass(frozen=True)
class Failure:
    """A play that did not complete: the service broke a rule, failed to start, or crashed."""

    error: str


PlayResult = Outcome | Failure


def _number(raw: Mapping[str, object], key: str) -> float:
    value = raw[key]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"adapter result `{key}` must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"adapter result `{key}` must be a finite number >= 0, got {value!r}")
    return number


def _latencies(raw: Mapping[str, object]) -> list[float]:
    values = raw[LATENCIES]
    if not isinstance(values, list | tuple) or not values:
        raise ValueError(f"adapter result `{LATENCIES}` must be a non-empty list of seconds")
    return [_number({LATENCIES: v}, LATENCIES) for v in values]


def parse(raw: object) -> Outcome:
    """Validate an adapter's return value. Raises ValueError saying what to fix."""
    if not isinstance(raw, Mapping):
        raise ValueError(f"adapter must return a mapping, got {type(raw).__name__}")
    unknown = sorted(str(k) for k in raw if k not in KNOWN_KEYS)
    if unknown:
        raise ValueError(
            f"adapter result has unknown keys {unknown}; allowed: {sorted(KNOWN_KEYS)}"
        )
    if LOSS not in raw:
        raise ValueError(f"adapter result needs `{LOSS}`")
    if LATENCIES not in raw and SLOWEST not in raw:
        raise ValueError(
            f"adapter result needs `{LATENCIES}` or `{SLOWEST}`: latency is a gate, "
            "so a play without it cannot be judged"
        )
    latencies = _latencies(raw) if LATENCIES in raw else []
    slowest_candidates = [*latencies]
    if SLOWEST in raw:
        slowest_candidates.append(_number(raw, SLOWEST))
    requests = raw.get(REQUESTS)
    if requests is not None and (
        isinstance(requests, bool) or not isinstance(requests, int) or requests < 0
    ):
        raise ValueError(f"adapter result `{REQUESTS}` must be an integer >= 0")
    return Outcome(
        loss=_number(raw, LOSS),
        slowest_s=max(slowest_candidates),
        p99_s=stats.percentile(latencies, P99) if latencies else None,
        requests=requests,
    )


def failure(error: BaseException) -> Failure:
    """A Failure that names the exception type, trimmed to fit a verdict file."""
    return Failure(f"{type(error).__name__}: {error}"[:ERROR_LIMIT])


def to_json(result: PlayResult) -> dict[str, object]:
    """The verdict file's form of one play."""
    if isinstance(result, Failure):
        return {"error": result.error}
    return {
        "loss": result.loss,
        "slowest_s": result.slowest_s,
        "p99_s": result.p99_s,
        "requests": result.requests,
    }
