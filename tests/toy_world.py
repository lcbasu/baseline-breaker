"""A tiny simulator and policy services, for tests only.

Each simulated day offers weighted items and a number of slots; the service picks which
items to take. Loss is the weight of everything left untaken. The reference policy takes
items in the order offered; the better policy takes the heaviest. Nothing here reaches
beyond localhost.
"""

from __future__ import annotations

import contextlib
import json
import random
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DAYS = 6
ITEMS = 5
SLOTS = 2
MAX_WEIGHT = 100
REQUEST_TIMEOUT_S = 5.0

Policy = Callable[[list[int], int], list[int]]


def in_order(weights: list[int], slots: int) -> list[int]:
    return list(range(min(slots, len(weights))))


def heaviest(weights: list[int], slots: int) -> list[int]:
    return sorted(range(len(weights)), key=lambda i: -weights[i])[:slots]


def lightest(weights: list[int], slots: int) -> list[int]:
    return sorted(range(len(weights)), key=lambda i: weights[i])[:slots]


def invalid(weights: list[int], slots: int) -> list[int]:
    return [len(weights) + 1]


def _handler(policy: Policy, delay_s: float) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: object) -> None:
            return None

        def _send(self, status: int, body: object) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._send(200 if self.path == "/ready" else 404, {"ok": self.path == "/ready"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            time.sleep(delay_s)
            self._send(200, {"take": policy(body["weights"], body["slots"])})

    return Handler


@contextlib.contextmanager
def serve(policy: Policy, delay_s: float = 0.0) -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(policy, delay_s))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def play(base_url: str, seed: int, profile: str | None) -> dict[str, object]:
    """The adapter contract: one simulated run against the service at `base_url`."""
    rng = random.Random(f"{seed}:{profile}")
    loss = 0
    latencies = []
    for _ in range(DAYS):
        weights = [rng.randint(1, MAX_WEIGHT) for _ in range(ITEMS)]
        request = urllib.request.Request(
            f"{base_url}/choose",
            data=json.dumps({"weights": weights, "slots": SLOTS}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        started = time.perf_counter()
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
            take = json.loads(response.read())["take"]
        latencies.append(time.perf_counter() - started)
        if len(take) > SLOTS or any(not 0 <= i < len(weights) for i in take):
            raise ValueError(f"service broke a rule: took {take} of {len(weights)} items")
        loss += sum(w for i, w in enumerate(weights) if i not in set(take))
    return {"loss": loss, "latencies_s": latencies, "requests": DAYS}
