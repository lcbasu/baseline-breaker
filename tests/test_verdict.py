import json
import pathlib
from datetime import UTC, datetime

import pytest

from baseline_breaker import verdict
from baseline_breaker.outcome import Failure, Outcome
from baseline_breaker.verdict import Pair, Requirement

REVISION = "a" * 40
OTHER = "b" * 40
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def ok(loss: float, slowest: float = 0.05) -> Outcome:
    return Outcome(loss=loss, slowest_s=slowest, p99_s=slowest, requests=10)


def pairs(reference: list[float], candidate: list[float], slowest: float = 0.05) -> list[Pair]:
    return [
        Pair(
            seed=i + 1,
            profile=None,
            candidate_first=i % 2 == 1,
            reference=ok(r),
            candidate=ok(c, slowest),
        )
        for i, (r, c) in enumerate(zip(reference, candidate, strict=True))
    ]


def decide(found: list[Pair], requirement: Requirement = Requirement.SUPERIOR) -> verdict.Verdict:
    return verdict.decide(
        found, revision=REVISION, reference_label="reference", requirement=requirement, now=NOW
    )


def failed(result: verdict.Verdict) -> list[str]:
    return [c.name for c in result.checks if not c.passed]


def test_a_clear_improvement_is_allowed() -> None:
    result = decide(pairs([100] * 10, [70, 72, 68, 75, 71, 69, 70, 73, 74, 66]))
    assert result.allowed
    assert result.summary["wins"] == 10
    assert isinstance(result.summary["lower_bound"], float)
    assert result.summary["lower_bound"] > 0


def test_the_same_loss_is_blocked_when_superiority_is_required() -> None:
    result = decide(pairs([100] * 10, [100] * 10))
    assert failed(result) == ["improvement"]


def test_the_same_loss_passes_non_inferiority() -> None:
    assert decide(pairs([100] * 10, [100] * 10), Requirement.NONINFERIOR).allowed


def test_a_small_regression_beyond_the_margin_fails_non_inferiority() -> None:
    result = decide(pairs([100] * 10, [103] * 10), Requirement.NONINFERIOR)
    assert failed(result) == ["improvement"]


def test_one_lucky_seed_does_not_pass() -> None:
    result = decide(pairs([100] * 10, [10, 100, 104, 103, 102, 101, 105, 100, 106, 102]))
    assert "improvement" in failed(result)


def test_a_broken_candidate_blocks_even_when_it_wins_elsewhere() -> None:
    found = pairs([100] * 10, [50] * 10)
    found[3] = Pair(4, None, True, ok(100), Failure("WorldError: late answer"))
    result = decide(found)
    assert "candidate_not_broken" in failed(result)
    assert "WorldError: late answer" in next(
        c.detail for c in result.checks if c.name == "candidate_not_broken"
    )


def test_a_broken_reference_blocks_and_says_to_fix_the_reference() -> None:
    found = pairs([100] * 10, [50] * 10)
    found[0] = Pair(1, None, False, Failure("ValueError: bad"), ok(50))
    result = decide(found)
    assert "reference_valid" in failed(result)
    assert "fix the reference" in result.checks[0].detail


def test_a_slow_candidate_is_blocked() -> None:
    result = decide(pairs([100] * 10, [50] * 10, slowest=0.51))
    assert failed(result) == ["latency"]


def test_exactly_the_budget_is_allowed() -> None:
    assert decide(pairs([100] * 10, [50] * 10, slowest=verdict.LATENCY_BUDGET_S)).allowed


def test_too_few_pairs_is_blocked() -> None:
    result = decide(pairs([100] * 7, [50] * 7))
    assert failed(result) == ["sample_size"]


def test_no_pairs_at_all() -> None:
    result = decide([])
    assert set(failed(result)) == {"sample_size", "improvement"}
    assert result.summary == {"pairs": 0}


def test_decide_rejects_short_revisions_and_bad_labels() -> None:
    with pytest.raises(ValueError, match="full commit id"):
        verdict.decide(
            [], revision="abc1234", reference_label="x", requirement=Requirement.SUPERIOR
        )
    with pytest.raises(ValueError, match="lowercase"):
        verdict.decide(
            [], revision=REVISION, reference_label="Bad Label", requirement=Requirement.SUPERIOR
        )


def test_write_then_gate_allows_the_measured_revision(tmp_path: pathlib.Path) -> None:
    path = verdict.write(decide(pairs([100] * 10, [60] * 10)), tmp_path / "verdicts")
    assert path.name == f"{REVISION[:12]}-vs-reference.json"
    document = json.loads(path.read_text())
    assert document["verdict"] == "allow"
    assert document["thresholds"]["latency_budget_s"] == verdict.LATENCY_BUDGET_S
    assert document["samples"][1]["order"] == "candidate-first"
    assert document["generated_at"] == "2026-12-21T12:00:00+00:00"
    assert verdict.gate(path, REVISION).passed
    assert not list((tmp_path / "verdicts").glob("*.tmp"))


def test_gate_blocks_a_stale_verdict(tmp_path: pathlib.Path) -> None:
    path = verdict.write(decide(pairs([100] * 10, [60] * 10)), tmp_path)
    result = verdict.gate(path, OTHER)
    assert not result.passed
    assert "stale" in result.message


def test_gate_blocks_a_block_verdict_and_names_the_checks(tmp_path: pathlib.Path) -> None:
    path = verdict.write(decide(pairs([100] * 10, [60] * 10, slowest=2.0)), tmp_path)
    result = verdict.gate(path, REVISION)
    assert not result.passed
    assert "latency" in result.message


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "no verdict file"),
        ("{not json", "not valid JSON"),
        ("[]", "not a schema"),
        ('{"schema_version": 99}', "not a schema"),
        (
            '{"schema_version": 1, "revision": "'
            + REVISION
            + '", "verdict": "allow?", "checks": 3}',
            "its verdict",
        ),
    ],
)
def test_gate_rejects_unreadable_files(
    tmp_path: pathlib.Path, content: str | None, message: str
) -> None:
    path = tmp_path / "v.json"
    if content is not None:
        path.write_text(content)
    result = verdict.gate(path, REVISION)
    assert not result.passed
    assert message in result.message
