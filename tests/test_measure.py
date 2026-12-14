import contextlib
import pathlib
import threading
from collections.abc import Iterator

import pytest

from baseline_breaker import measure
from baseline_breaker.outcome import Failure, Outcome
from baseline_breaker.services import ServiceError

REVISION = "c" * 40


class FakeService:
    def __init__(self, label: str, loss: float, fail_start: bool = False) -> None:
        self.label = label
        self.loss = loss
        self.fail_start = fail_start
        self.starts = 0

    def prepare(self) -> None:
        return None

    def cleanup(self) -> None:
        return None

    @contextlib.contextmanager
    def running(self) -> Iterator[str]:
        self.starts += 1
        if self.fail_start:
            raise ServiceError("would not start")
        yield f"fake://{self.label}"


def test_seeds_are_derived_from_the_revision_and_stable() -> None:
    first = measure.derive_seeds(REVISION, 6, ["a", "b", "c"])
    assert first == measure.derive_seeds(REVISION, 6, ["a", "b", "c"])
    assert [s.profile for s in first] == ["a", "b", "c", "a", "b", "c"]
    assert [s.candidate_first for s in first] == [False, True] * 3
    assert all(1 <= s.seed < measure.SEED_SPACE for s in first)
    assert len({s.seed for s in first}) == 6


def test_a_new_revision_meets_new_seeds() -> None:
    old = {s.seed for s in measure.derive_seeds(REVISION, 8, [])}
    new = {s.seed for s in measure.derive_seeds("d" * 40, 8, [])}
    assert not old & new


def test_no_profiles_means_none() -> None:
    assert all(s.profile is None for s in measure.derive_seeds(REVISION, 3, []))


def test_derive_seeds_rejects_zero() -> None:
    with pytest.raises(ValueError, match=">= 1"):
        measure.derive_seeds(REVISION, 0, [])


def loss_by_url(url: str, seed: int, profile: str | None) -> dict[str, object]:
    return {"loss": 100 if url.endswith("reference") else 60, "slowest_s": 0.01}


def test_run_pairs_plays_both_sides_in_alternating_order() -> None:
    order: list[str] = []

    def play(url: str, seed: int, profile: str | None) -> dict[str, object]:
        order.append(url.removeprefix("fake://"))
        return loss_by_url(url, seed, profile)

    candidate, reference = FakeService("candidate", 60), FakeService("reference", 100)
    lines: list[str] = []
    pairs = measure.run_pairs(
        play, candidate, reference, measure.derive_seeds(REVISION, 4, []), lines.append
    )
    assert order == ["reference", "candidate", "candidate", "reference"] * 2
    assert all(isinstance(p.reference, Outcome) and p.reference.loss == 100 for p in pairs)
    assert all(isinstance(p.candidate, Outcome) and p.candidate.loss == 60 for p in pairs)
    assert candidate.starts == reference.starts == 4
    assert lines[0].startswith("[1/4] seed ")


def test_a_service_that_will_not_start_is_a_failure_not_a_crash() -> None:
    candidate = FakeService("candidate", 60, fail_start=True)
    pairs = measure.run_pairs(
        loss_by_url, candidate, FakeService("reference", 100), measure.derive_seeds(REVISION, 2, [])
    )
    assert all(
        isinstance(p.candidate, Failure) and "would not start" in p.candidate.error for p in pairs
    )
    assert all(isinstance(p.reference, Outcome) for p in pairs)


def test_an_adapter_error_or_bad_result_is_a_failure() -> None:
    def broken(url: str, seed: int, profile: str | None) -> object:
        if url.endswith("candidate"):
            raise RuntimeError("rule broken on day 3")
        return {"loss": 1}

    pairs = measure.run_pairs(
        broken,
        FakeService("candidate", 0),
        FakeService("reference", 0),
        measure.derive_seeds(REVISION, 1, []),
    )
    assert isinstance(pairs[0].candidate, Failure)
    assert "rule broken on day 3" in pairs[0].candidate.error
    assert isinstance(pairs[0].reference, Failure)
    assert "latency is a gate" in pairs[0].reference.error


def test_exclusive_lock_serialises_heavy_runs(tmp_path: pathlib.Path) -> None:
    lock = tmp_path / "locks" / "heavy.lock"
    held = threading.Event()
    release = threading.Event()

    def holder() -> None:
        with measure.exclusive(lock):
            held.set()
            release.wait(5)

    thread = threading.Thread(target=holder)
    thread.start()
    assert held.wait(5)
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    with (
        pytest.raises(TimeoutError, match="another heavy run"),
        measure.exclusive(lock, timeout_s=3, clock=lambda: now[0], sleep=sleep),
    ):
        pass
    release.set()
    thread.join(5)
    with measure.exclusive(lock, timeout_s=1):
        pass
