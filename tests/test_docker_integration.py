"""Opt-in: build and run a real container the way `bb measure --candidate-dir` does.

Pulls a public base image, so it stays out of the default run. Run it with
`BB_DOCKER_TESTS=1 uv run pytest tests/test_docker_integration.py`.
"""

import os
import pathlib

import pytest

from baseline_breaker import measure
from baseline_breaker.outcome import Outcome
from baseline_breaker.services import DockerService, UrlService
from tests import toy_world

FOLDER = pathlib.Path(__file__).resolve().parent / "fixtures" / "docker-service"

pytestmark = pytest.mark.skipif(
    os.environ.get("BB_DOCKER_TESTS") != "1", reason="set BB_DOCKER_TESTS=1 to run Docker tests"
)


def test_a_folder_built_service_plays_fresh_each_time() -> None:
    candidate = DockerService(label="candidate", context_dir=str(FOLDER), ready_path="/ready")
    candidate.prepare()
    try:
        with toy_world.serve(toy_world.in_order) as reference_url:
            reference = UrlService(label="reference", base_url=reference_url, ready_path="/ready")
            reference.prepare()
            pairs = measure.run_pairs(
                toy_world.play, candidate, reference, measure.derive_seeds("f" * 40, 2, [])
            )
    finally:
        candidate.cleanup()
    for pair in pairs:
        assert isinstance(pair.candidate, Outcome), pair.candidate
        assert isinstance(pair.reference, Outcome)
        assert pair.candidate.loss <= pair.reference.loss
