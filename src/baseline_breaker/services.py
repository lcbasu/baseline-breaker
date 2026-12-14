"""Services under measurement: one already running at a URL, or one built from a folder.

A folder-built service gets a fresh container for every play, limited to the CPU and
memory a judge's isolated run gives it, so no play inherits another's state and latency
is measured on the hardware that counts.
"""

from __future__ import annotations

import contextlib
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Protocol

# A judge's isolated run: 2 vCPU, 3 GiB, the service on port 8080 named by $PORT,
# 60 s to its first healthy answer.
CPUS = "2"
MEMORY = "3g"
CONTAINER_PORT = 8080
READY_TIMEOUT_S = 60.0
BUILD_TIMEOUT_S = 900.0
DOCKER_TIMEOUT_S = 60.0
PROBE_TIMEOUT_S = 2.0
FIRST_BACKOFF_S = 0.2
MAX_BACKOFF_S = 2.0
HTTP_OK = 200
OUTPUT_TAIL = 2_000
LOCALHOST = "127.0.0.1"


class ServiceError(RuntimeError):
    """A service could not be built, started or reached."""


class Runner(Protocol):
    def __call__(self, args: Sequence[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
        """Run a command and return its completed process; never raises on exit status."""
        ...


def run_command(args: Sequence[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            list(args), capture_output=True, text=True, timeout=timeout_s, check=False
        )
    except subprocess.TimeoutExpired as error:
        raise ServiceError(f"`{' '.join(args[:3])} ...` took longer than {timeout_s} s") from error
    except FileNotFoundError as error:
        raise ServiceError(f"`{args[0]}` is not installed or not on PATH") from error


def http_ready(url: str, timeout_s: float = PROBE_TIMEOUT_S) -> bool:
    """Whether GET `url` answers 200 right now."""
    try:
        with urllib.request.urlopen(url, timeout=timeout_s) as response:  # noqa: S310
            return bool(response.status == HTTP_OK)
    except (urllib.error.URLError, OSError, ValueError):
        return False


def wait_ready(
    url: str,
    *,
    probe: Callable[[str], bool] = http_ready,
    timeout_s: float = READY_TIMEOUT_S,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Poll `url` with exponential backoff until it is ready or `timeout_s` passes."""
    deadline = clock() + timeout_s
    delay = FIRST_BACKOFF_S
    while True:
        if probe(url):
            return
        remaining = deadline - clock()
        if remaining <= 0:
            raise ServiceError(f"{url} did not answer 200 within {timeout_s} s")
        sleep(min(delay, remaining))
        delay = min(delay * 2, MAX_BACKOFF_S)


def free_port() -> int:
    """A localhost TCP port that is free right now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((LOCALHOST, 0))
        return int(sock.getsockname()[1])


class Service(Protocol):
    label: str

    def prepare(self) -> None:
        """Do one-time work, such as building an image."""
        ...

    def running(self) -> contextlib.AbstractContextManager[str]:
        """A context in which the service is up; yields its base URL."""
        ...

    def cleanup(self) -> None:
        """Undo `prepare`, such as removing a built image."""
        ...


@dataclass
class UrlService:
    """A service someone else started. Its state carries over between plays."""

    label: str
    base_url: str
    ready_path: str
    probe: Callable[[str], bool] = http_ready
    ready_timeout_s: float = READY_TIMEOUT_S

    def prepare(self) -> None:
        wait_ready(
            self.base_url.rstrip("/") + self.ready_path,
            probe=self.probe,
            timeout_s=self.ready_timeout_s,
        )

    @contextlib.contextmanager
    def running(self) -> Iterator[str]:
        yield self.base_url.rstrip("/")

    def cleanup(self) -> None:
        return None


def _tail(text: str) -> str:
    return text.strip()[-OUTPUT_TAIL:]


@dataclass
class DockerService:
    """A service built from a folder's Dockerfile, run fresh for every play."""

    label: str
    context_dir: str
    ready_path: str
    container_port: int = CONTAINER_PORT
    runner: Runner = run_command
    wait: Callable[[str], None] = wait_ready
    port_picker: Callable[[], int] = free_port
    image: str = field(default="")

    def __post_init__(self) -> None:
        if not self.image:
            self.image = f"baseline-breaker-{self.label}:{uuid.uuid4().hex[:12]}"

    def prepare(self) -> None:
        done = self.runner(["docker", "build", "-t", self.image, self.context_dir], BUILD_TIMEOUT_S)
        if done.returncode != 0:
            raise ServiceError(
                f"docker build of {self.context_dir} failed:\n{_tail(done.stderr or done.stdout)}"
            )

    @contextlib.contextmanager
    def running(self) -> Iterator[str]:
        port = self.port_picker()
        started = self.runner(
            [
                "docker", "run", "-d", "--rm",
                "--cpus", CPUS, "--memory", MEMORY,
                "-e", f"PORT={self.container_port}",
                "-p", f"{LOCALHOST}:{port}:{self.container_port}",
                self.image,
            ],
            DOCKER_TIMEOUT_S,
        )  # fmt: skip
        if started.returncode != 0:
            raise ServiceError(f"docker run {self.image} failed:\n{_tail(started.stderr)}")
        container = started.stdout.strip()
        base_url = f"http://{LOCALHOST}:{port}"
        try:
            self.wait(base_url + self.ready_path)
            yield base_url
        finally:
            self.runner(["docker", "rm", "-f", container], DOCKER_TIMEOUT_S)

    def cleanup(self) -> None:
        # Every measurement builds its own tag; removing it keeps the disk from filling up.
        self.runner(["docker", "image", "rm", "-f", self.image], DOCKER_TIMEOUT_S)
