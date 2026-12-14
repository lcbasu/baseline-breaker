"""Play the same seeds against a candidate and a reference, one play at a time.

Seeds come from the candidate's revision, so every revision meets runs it has never seen
and no one can tune a service to a fixed seed. The order alternates per seed, so neither
service always plays on a machine the other has just warmed.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import os
import pathlib
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from baseline_breaker import outcome
from baseline_breaker.adapter import PlayFunction
from baseline_breaker.services import Service
from baseline_breaker.verdict import Pair

SEED_SPACE = 2**31 - 1
SEED_BYTES = 8
LOCK_POLL_S = 1.0
DEFAULT_LOCK_TIMEOUT_S = 3_600.0


@dataclass(frozen=True)
class Slot:
    """One scheduled seed: which run, which profile, which service plays first."""

    seed: int
    profile: str | None
    candidate_first: bool


def derive_seeds(revision: str, count: int, profiles: Sequence[str]) -> list[Slot]:
    """`count` seeds from the revision, profiles taken in turn, order alternating."""
    if count < 1:
        raise ValueError(f"sample count must be >= 1, got {count}")
    slots = []
    for index in range(count):
        digest = hashlib.sha256(f"{revision}:{index}".encode()).digest()
        seed = 1 + int.from_bytes(digest[:SEED_BYTES], "big") % (SEED_SPACE - 1)
        profile = profiles[index % len(profiles)] if profiles else None
        slots.append(Slot(seed=seed, profile=profile, candidate_first=index % 2 == 1))
    return slots


def play_once(
    play: PlayFunction, service: Service, seed: int, profile: str | None
) -> outcome.PlayResult:
    """One play. Anything that goes wrong, including a service that will not start, is a
    Failure for that service rather than a crash of the whole measurement."""
    try:
        with service.running() as base_url:
            return outcome.parse(play(base_url, seed, profile))
    except Exception as error:  # noqa: BLE001 - every failure is evidence, recorded per play
        return outcome.failure(error)


def run_pairs(
    play: PlayFunction,
    candidate: Service,
    reference: Service,
    slots: Sequence[Slot],
    log: Callable[[str], None] = lambda _line: None,
) -> list[Pair]:
    """Play every slot against both services and pair the results."""
    pairs = []
    for number, slot in enumerate(slots, 1):
        if slot.candidate_first:
            candidate_result = play_once(play, candidate, slot.seed, slot.profile)
            reference_result = play_once(play, reference, slot.seed, slot.profile)
        else:
            reference_result = play_once(play, reference, slot.seed, slot.profile)
            candidate_result = play_once(play, candidate, slot.seed, slot.profile)
        pair = Pair(
            seed=slot.seed,
            profile=slot.profile,
            candidate_first=slot.candidate_first,
            reference=reference_result,
            candidate=candidate_result,
        )
        log(f"[{number}/{len(slots)}] seed {slot.seed} {slot.profile or ''}: "
            f"reference {_short(pair.reference)}, candidate {_short(pair.candidate)}")  # fmt: skip
        pairs.append(pair)
    return pairs


def _short(result: outcome.PlayResult) -> str:
    if isinstance(result, outcome.Failure):
        return f"broke ({result.error})"
    return f"loss {result.loss:g}, slowest {result.slowest_s:.3f} s"


@contextlib.contextmanager
def exclusive(
    path: pathlib.Path,
    timeout_s: float = DEFAULT_LOCK_TIMEOUT_S,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[None]:
    """Hold an exclusive lock on `path`, so heavy runs on one machine never overlap and
    skew each other's latency. Waits up to `timeout_s` for another holder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    deadline = clock() + timeout_s
    try:
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if clock() >= deadline:
                    raise TimeoutError(
                        f"{path} stayed locked for {timeout_s} s; another heavy run is "
                        "still going. Wait for it, then run again"
                    ) from None
                sleep(LOCK_POLL_S)
        yield
    finally:
        os.close(descriptor)
