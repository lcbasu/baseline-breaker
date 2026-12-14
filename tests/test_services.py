import subprocess
from collections.abc import Sequence

import pytest

from baseline_breaker import services
from baseline_breaker.services import DockerService, ServiceError, UrlService
from tests import toy_world


class FakeDocker:
    def __init__(self, fail: str | None = None) -> None:
        self.calls: list[list[str]] = []
        self.fail = fail

    def __call__(self, args: Sequence[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(args))
        code = 1 if self.fail and self.fail == args[1] else 0
        out = "container123\n" if args[1] == "run" else ""
        return subprocess.CompletedProcess(list(args), code, out, "it went wrong")


def docker(fake: FakeDocker, wait: object = None) -> DockerService:
    return DockerService(
        label="candidate",
        context_dir="stage-1",
        ready_path="/ready",
        runner=fake,
        wait=wait or (lambda _url: None),  # type: ignore[arg-type]
        port_picker=lambda: 4321,
        image="img:tag",
    )


def test_docker_service_builds_runs_with_judge_limits_and_cleans_up() -> None:
    fake = FakeDocker()
    service = docker(fake)
    service.prepare()
    with service.running() as url:
        assert url == "http://127.0.0.1:4321"
    build, run, remove = fake.calls
    assert build == ["docker", "build", "-t", "img:tag", "stage-1"]
    assert run[run.index("--cpus") + 1] == "2"
    assert run[run.index("--memory") + 1] == "3g"
    assert "PORT=8080" in run
    assert "127.0.0.1:4321:8080" in run
    assert remove == ["docker", "rm", "-f", "container123"]
    service.cleanup()
    assert fake.calls[-1] == ["docker", "image", "rm", "-f", "img:tag"]


def test_docker_service_removes_the_container_when_it_never_gets_ready() -> None:
    fake = FakeDocker()

    def never(_url: str) -> None:
        raise ServiceError("not ready")

    with pytest.raises(ServiceError, match="not ready"), docker(fake, never).running():
        pass
    assert fake.calls[-1][:3] == ["docker", "rm", "-f"]


def test_docker_build_failure_says_what_failed() -> None:
    with pytest.raises(ServiceError, match="docker build of stage-1 failed"):
        docker(FakeDocker(fail="build")).prepare()


def test_docker_run_failure() -> None:
    with (
        pytest.raises(ServiceError, match="docker run img:tag failed"),
        docker(FakeDocker(fail="run")).running(),
    ):
        pass


def test_default_image_name_is_unique_per_service() -> None:
    first = DockerService(label="x", context_dir=".", ready_path="/")
    second = DockerService(label="x", context_dir=".", ready_path="/")
    assert first.image != second.image
    assert first.image.startswith("baseline-breaker-x:")


def test_wait_ready_backs_off_until_ready() -> None:
    answers = iter([False, False, True])
    slept: list[float] = []
    now = [0.0]

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    services.wait_ready("u", probe=lambda _u: next(answers), clock=lambda: now[0], sleep=sleep)
    assert slept == [0.2, 0.4]


def test_wait_ready_gives_up_at_the_deadline() -> None:
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    with pytest.raises(ServiceError, match="did not answer 200 within 3"):
        services.wait_ready(
            "u", probe=lambda _u: False, timeout_s=3, clock=lambda: now[0], sleep=sleep
        )
    assert now[0] == pytest.approx(3.0)


def test_http_ready_against_a_local_service() -> None:
    with toy_world.serve(toy_world.in_order) as url:
        assert services.http_ready(url + "/ready")
        assert not services.http_ready(url + "/missing")
    assert not services.http_ready("http://127.0.0.1:9/ready", timeout_s=0.2)
    assert not services.http_ready("not a url")


def test_url_service_prepare_and_running() -> None:
    with toy_world.serve(toy_world.in_order) as url:
        service = UrlService(label="reference", base_url=url + "/", ready_path="/ready")
        service.prepare()
        with service.running() as base:
            assert base == url
        service.cleanup()


def test_run_command_reports_missing_programs_and_timeouts() -> None:
    with pytest.raises(ServiceError, match="not installed"):
        services.run_command(["definitely-not-a-program-bb"], 5)
    with pytest.raises(ServiceError, match="took longer"):
        services.run_command(["sleep", "2"], 0.1)
    assert services.run_command(["true"], 5).returncode == 0


def test_free_port_is_a_port() -> None:
    assert 0 < services.free_port() < 65_536
