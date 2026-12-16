"""Turn paired plays into an allow-or-block verdict, and check a verdict before acceptance.

The thresholds are module constants on purpose. They are fixed before any run and are not
command-line options, so no seat can loosen a gate to get its revision through.
"""

from __future__ import annotations

import json
import pathlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from baseline_breaker import stats
from baseline_breaker.outcome import Failure, Outcome, PlayResult, to_json

SCHEMA_VERSION = 1
# The judge's limit is 1 s per request on 2 vCPU. Half of it leaves room for a slower host.
LATENCY_BUDGET_S = 0.5
# Fewer paired samples than this cannot separate a real gain from seed noise.
MIN_PAIRS = 8
CONFIDENCE = 0.95
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20_261_221
# Against the last accepted revision, a candidate may be this much worse and still pass,
# so a correctness fix that costs nothing measurable is not blocked by noise.
NONINFERIORITY_MARGIN = 0.01
ALLOW = "allow"
BLOCK = "block"
LABEL = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
# A full commit id (SHA-1 or SHA-256), as `git rev-parse HEAD` prints it.
REVISION = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
REVISION_PREFIX = 12


class Requirement(StrEnum):
    """How much better than the reference the candidate must be."""

    SUPERIOR = "superior"
    NONINFERIOR = "noninferior"


@dataclass(frozen=True)
class Pair:
    """One seed played against both services."""

    seed: int
    profile: str | None
    candidate_first: bool
    reference: PlayResult
    candidate: PlayResult


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class Verdict:
    revision: str
    reference_label: str
    requirement: Requirement
    generated_at: str
    checks: tuple[Check, ...]
    summary: dict[str, object]
    pairs: tuple[Pair, ...]

    @property
    def allowed(self) -> bool:
        return all(check.passed for check in self.checks)


def validate_revision(revision: str) -> str:
    if not REVISION.match(revision):
        raise ValueError(
            f"revision must be a full commit id from `git rev-parse HEAD`, got {revision!r}"
        )
    return revision


def validate_label(label: str) -> str:
    if not LABEL.match(label):
        raise ValueError(
            f"reference label must be lowercase letters, digits and dashes, got {label!r}"
        )
    return label


def _improvement_floor(requirement: Requirement) -> float:
    return 0.0 if requirement is Requirement.SUPERIOR else -NONINFERIORITY_MARGIN


def _broken(pairs: tuple[Pair, ...], side: str) -> list[str]:
    found = []
    for pair in pairs:
        result = pair.reference if side == "reference" else pair.candidate
        if isinstance(result, Failure):
            found.append(f"seed {pair.seed}: {result.error}")
    return found


def _completed(pairs: tuple[Pair, ...]) -> list[tuple[Outcome, Outcome]]:
    return [
        (pair.reference, pair.candidate)
        for pair in pairs
        if isinstance(pair.reference, Outcome) and isinstance(pair.candidate, Outcome)
    ]


def _summary(completed: list[tuple[Outcome, Outcome]]) -> dict[str, object]:
    if not completed:
        return {"pairs": 0}
    relative = [stats.relative_improvement(r.loss, c.loss) for r, c in completed]
    p99s = [c.p99_s for _, c in completed if c.p99_s is not None]
    return {
        "pairs": len(completed),
        "mean_relative_improvement": round(stats.mean(relative), 6),
        "lower_bound": round(
            stats.bootstrap_lower_bound(relative, CONFIDENCE, BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED),
            6,
        ),
        # Each sample floored at 0 before averaging: what a scorer that never goes
        # negative per sample would see.
        "clamped_mean_relative_improvement": round(stats.mean([max(0.0, r) for r in relative]), 6),
        "wins": sum(1 for r in relative if r > 0),
        "ties": sum(1 for r in relative if r == 0),
        "losses": sum(1 for r in relative if r < 0),
        "reference_mean_loss": round(stats.mean([r.loss for r, _ in completed]), 6),
        "candidate_mean_loss": round(stats.mean([c.loss for _, c in completed]), 6),
        "candidate_slowest_s": max(c.slowest_s for _, c in completed),
        "candidate_p99_s": max(p99s) if p99s else None,
        "reference_slowest_s": max(r.slowest_s for r, _ in completed),
    }


def _latency_check(pairs: tuple[Pair, ...]) -> Check:
    slow = [
        f"seed {pair.seed}: {pair.candidate.slowest_s:.3f} s"
        for pair in pairs
        if isinstance(pair.candidate, Outcome) and pair.candidate.slowest_s > LATENCY_BUDGET_S
    ]
    return Check(
        "latency",
        not slow,
        f"slowest request over {LATENCY_BUDGET_S} s on {len(slow)} sample(s): {'; '.join(slow)}"
        if slow
        else f"every request within {LATENCY_BUDGET_S} s",
    )


def _improvement_check(summary: dict[str, object], requirement: Requirement) -> Check:
    floor = _improvement_floor(requirement)
    bound = summary.get("lower_bound")
    if not isinstance(bound, float):
        return Check("improvement", False, "no completed pair to compare")
    passed = bound > floor if requirement is Requirement.SUPERIOR else bound >= floor
    relation = ">" if requirement is Requirement.SUPERIOR else ">="
    return Check(
        "improvement",
        passed,
        f"{CONFIDENCE:.0%} lower bound of mean relative improvement is {bound:+.4f}; "
        f"{requirement.value} needs {relation} {floor:+.4f} "
        f"(mean {summary['mean_relative_improvement']:+.4f}, "
        f"{summary['wins']} wins / {summary['ties']} ties / {summary['losses']} losses)",
    )


def decide(
    pairs: list[Pair],
    *,
    revision: str,
    reference_label: str,
    requirement: Requirement,
    now: datetime | None = None,
) -> Verdict:
    """Apply every gate to the paired plays. The verdict allows only if all pass."""
    frozen = tuple(pairs)
    reference_broken = _broken(frozen, "reference")
    candidate_broken = _broken(frozen, "candidate")
    completed = _completed(frozen)
    summary = _summary(completed)
    checks = (
        Check(
            "reference_valid",
            not reference_broken,
            "the reference broke, so nothing can be certified; fix the reference first: "
            + "; ".join(reference_broken)
            if reference_broken
            else "the reference completed every sample",
        ),
        Check(
            "candidate_not_broken",
            not candidate_broken,
            "; ".join(candidate_broken)
            if candidate_broken
            else "the candidate completed every sample",
        ),
        _latency_check(frozen),
        Check(
            "sample_size",
            len(completed) >= MIN_PAIRS,
            f"{len(completed)} completed pair(s); at least {MIN_PAIRS} needed",
        ),
        _improvement_check(summary, requirement),
    )
    return Verdict(
        revision=validate_revision(revision),
        reference_label=validate_label(reference_label),
        requirement=requirement,
        generated_at=(now or datetime.now(UTC)).isoformat(timespec="seconds"),
        checks=checks,
        summary=summary,
        pairs=frozen,
    )


def to_json_document(verdict: Verdict) -> dict[str, object]:
    return {
        "schema_version": SCHEMA_VERSION,
        "verdict": ALLOW if verdict.allowed else BLOCK,
        "revision": verdict.revision,
        "reference": verdict.reference_label,
        "requirement": verdict.requirement.value,
        "generated_at": verdict.generated_at,
        "thresholds": {
            "latency_budget_s": LATENCY_BUDGET_S,
            "min_pairs": MIN_PAIRS,
            "confidence": CONFIDENCE,
            "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "noninferiority_margin": NONINFERIORITY_MARGIN,
        },
        "checks": [
            {"name": c.name, "passed": c.passed, "detail": c.detail} for c in verdict.checks
        ],
        "summary": verdict.summary,
        "samples": [
            {
                "seed": p.seed,
                "profile": p.profile,
                "order": "candidate-first" if p.candidate_first else "reference-first",
                "reference": to_json(p.reference),
                "candidate": to_json(p.candidate),
            }
            for p in verdict.pairs
        ],
    }


def file_name(revision: str, reference_label: str) -> str:
    """`<first 12 of revision>-vs-<label>.json`: one file per revision and reference."""
    return f"{revision[:REVISION_PREFIX]}-vs-{reference_label}.json"


def write(verdict: Verdict, folder: pathlib.Path) -> pathlib.Path:
    """Write the verdict file atomically, so a reader never sees half a verdict."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / file_name(verdict.revision, verdict.reference_label)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(to_json_document(verdict), indent=2) + "\n")
    temporary.replace(target)
    return target


@dataclass(frozen=True)
class GateResult:
    passed: bool
    message: str


def gate(path: pathlib.Path, revision: str) -> GateResult:
    """Whether the verdict file at `path` allows exactly `revision`.

    A verdict for another revision is stale and blocks, however good it was.
    """
    try:
        document = json.loads(path.read_text())
    except FileNotFoundError:
        return GateResult(False, f"{path}: no verdict file; the Measurer has not measured it")
    except json.JSONDecodeError as error:
        return GateResult(False, f"{path}: not valid JSON ({error.msg}); re-run the measurement")
    if not isinstance(document, dict) or document.get("schema_version") != SCHEMA_VERSION:
        return GateResult(False, f"{path}: not a schema {SCHEMA_VERSION} verdict file")
    measured = document.get("revision")
    if measured != revision:
        return GateResult(
            False, f"{path}: measures revision {measured}, not {revision}; it is stale"
        )
    if document.get("verdict") != ALLOW:
        checks = document.get("checks")
        failed = [
            str(c.get("name"))
            for c in (checks if isinstance(checks, list) else [])
            if isinstance(c, dict) and not c.get("passed")
        ]
        return GateResult(False, f"{path}: blocked by {', '.join(failed) or 'its verdict'}")
    return GateResult(True, f"{path}: allows {measured} against {document.get('reference')}")
