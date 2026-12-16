"""Load the function that plays one simulated run against a running service.

The adapter is the only job-specific code the Measurer writes. Its contract:

    def play(base_url: str, seed: int, profile: str | None) -> dict

It returns `loss` and either `latencies_s` (every request's seconds) or `slowest_s`, and
raises if the service broke a rule. See `outcome.parse` for the exact shape.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
from collections.abc import Callable
from typing import cast

PlayFunction = Callable[[str, int, str | None], object]
SEPARATOR = ":"
MODULE_NAME = "baseline_breaker_adapter"


def parse_spec(spec: str) -> tuple[pathlib.Path, str]:
    """Split `path/to/file.py:function` into its parts, rejecting anything else."""
    path_text, sep, function = spec.rpartition(SEPARATOR)
    if not sep or not path_text or not function.isidentifier():
        raise ValueError(f"adapter must look like path/to/file.py:function, got {spec!r}")
    path = pathlib.Path(path_text)
    if path.suffix != ".py":
        raise ValueError(f"adapter file must be a .py file, got {path_text!r}")
    return path, function


def load(spec: str) -> PlayFunction:
    """Import the adapter file and return its play function.

    The adapter's own folder goes first on sys.path, so it can import helpers that sit
    beside it, such as a simulator shipped with the job.
    """
    path, function = parse_spec(spec)
    if not path.is_file():
        raise FileNotFoundError(f"adapter file {path} does not exist")
    module_spec = importlib.util.spec_from_file_location(MODULE_NAME, path)
    if module_spec is None or module_spec.loader is None:
        raise ImportError(f"cannot import adapter file {path}")
    module = importlib.util.module_from_spec(module_spec)
    folder = str(path.resolve().parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    module_spec.loader.exec_module(module)
    play = getattr(module, function, None)
    if not callable(play):
        raise AttributeError(f"adapter file {path} has no function `{function}`")
    return cast(PlayFunction, play)
