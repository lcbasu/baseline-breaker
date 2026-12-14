"""`bb`: the commands the factory's seats run.

    bb measure    play a candidate and a reference on the same seeds; write a verdict
    bb gate       exit 0 only if every verdict file allows exactly this revision
    bb mandates   check that mandates are generic and say what each seat runs
    bb isolation  check that seats start without your own instructions, hooks or memory
    bb locked     run any heavy command under the lock every heavy run shares

Exit codes: 0 pass, 1 a gate or check failed, 2 the command was used wrongly.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import pathlib
import subprocess
import sys
from collections.abc import Sequence

from baseline_breaker import adapter, isolation, mandates, measure, verdict
from baseline_breaker.services import (
    READY_TIMEOUT_S,
    DockerService,
    Service,
    ServiceError,
    UrlService,
    wait_ready,
)

PASS = 0
FAIL = 1
USAGE = 2
CANDIDATE = "candidate"
REFERENCE = "reference"
DEFAULT_SAMPLES = 12


def _error(message: str) -> int:
    print(f"bb: {message}", file=sys.stderr)
    return USAGE


def _service(
    label: str,
    url: str | None,
    folder: str | None,
    ready_path: str,
    ready_timeout_s: float = READY_TIMEOUT_S,
) -> Service:
    if folder is not None:
        return DockerService(
            label=label,
            context_dir=folder,
            ready_path=ready_path,
            wait=functools.partial(wait_ready, timeout_s=ready_timeout_s),
        )
    if url is not None:
        return UrlService(
            label=label, base_url=url, ready_path=ready_path, ready_timeout_s=ready_timeout_s
        )
    raise ValueError(f"give --{label}-url or --{label}-dir")


def _profiles(text: str | None) -> list[str]:
    if not text:
        return []
    profiles = [p.strip() for p in text.split(",")]
    if any(not p for p in profiles):
        raise ValueError(f"--profiles must be comma-separated names, got {text!r}")
    return profiles


def _load_adapter(spec: str) -> adapter.PlayFunction:
    try:
        return adapter.load(spec)
    except (ValueError, OSError, AttributeError):
        raise
    except Exception as error:  # any import-time error in the adapter file, reported as such
        raise ImportError(
            f"adapter {spec} failed to import: {type(error).__name__}: {error}"
        ) from error


def cmd_measure(args: argparse.Namespace) -> int:
    if args.samples < verdict.MIN_PAIRS:
        return _error(
            f"--samples {args.samples} is below the {verdict.MIN_PAIRS} pairs a verdict needs; "
            "it would block on sample size"
        )
    if args.ready_timeout <= 0:
        return _error(f"--ready-timeout must be above 0 seconds, got {args.ready_timeout}")
    if not args.ready_path.startswith("/"):
        return _error(f"--ready-path must start with /, got {args.ready_path!r}")
    try:
        verdict.validate_revision(args.revision)
        verdict.validate_label(args.reference_label)
        profiles = _profiles(args.profiles)
        play = _load_adapter(args.adapter)
        candidate = _service(
            CANDIDATE, args.candidate_url, args.candidate_dir, args.ready_path, args.ready_timeout
        )
        reference = _service(
            REFERENCE, args.reference_url, args.reference_dir, args.ready_path, args.ready_timeout
        )
    except (ValueError, OSError, ImportError, AttributeError) as error:
        return _error(str(error))

    def log(line: str) -> None:
        print(line, file=sys.stderr, flush=True)

    slots = measure.derive_seeds(args.revision, args.samples, profiles)
    lock = pathlib.Path(args.lock) if args.lock else None
    try:
        with measure.exclusive(lock, args.lock_timeout) if lock else contextlib.nullcontext():
            try:
                for service in (reference, candidate):
                    service.prepare()
                pairs = measure.run_pairs(play, candidate, reference, slots, log)
            finally:
                for service in (reference, candidate):
                    service.cleanup()
    except (ServiceError, TimeoutError) as error:
        print(f"bb: {error}", file=sys.stderr)
        return FAIL
    result = verdict.decide(
        pairs,
        revision=args.revision,
        reference_label=args.reference_label,
        requirement=verdict.Requirement(args.require),
    )
    path = verdict.write(result, pathlib.Path(args.out))
    for check in result.checks:
        print(f"{'pass' if check.passed else 'FAIL'}  {check.name}: {check.detail}")
    print(f"verdict: {'allow' if result.allowed else 'block'}  ({path})")
    return PASS if result.allowed else FAIL


def cmd_gate(args: argparse.Namespace) -> int:
    try:
        verdict.validate_revision(args.revision)
    except ValueError as error:
        return _error(str(error))
    results = [verdict.gate(pathlib.Path(p), args.revision) for p in args.verdicts]
    for result in results:
        print(f"{'pass' if result.passed else 'FAIL'}  {result.message}")
    return PASS if all(r.passed for r in results) else FAIL


def cmd_mandates(args: argparse.Namespace) -> int:
    try:
        vocabulary = mandates.load_terms(pathlib.Path(args.vocabulary))
        words = mandates.load_terms(pathlib.Path(args.words)) if args.words else frozenset()
    except (OSError, ValueError) as error:
        return _error(str(error))
    problems = mandates.lint_folder(pathlib.Path(args.folder), vocabulary, words)
    for problem in problems:
        print(problem)
    print(f"{len(problems)} problem(s)" if problems else "ok: mandates are generic and complete")
    return FAIL if problems else PASS


def cmd_isolation(args: argparse.Namespace) -> int:
    claude = pathlib.Path(args.claude_home).expanduser()
    codex = pathlib.Path(args.codex_home).expanduser()
    workspace = pathlib.Path(args.workspace).expanduser()
    findings = isolation.check_homes(claude, codex, workspace)
    if args.after_run:
        findings += isolation.check_sessions(
            workspace,
            claude,
            codex,
            pathlib.Path(args.own_claude_home).expanduser(),
            pathlib.Path(args.own_codex_home).expanduser(),
        )
    for finding in findings:
        print(finding)
    print(f"{len(findings)} finding(s)" if findings else "ok: seats start clean")
    return FAIL if findings else PASS


def cmd_locked(args: argparse.Namespace) -> int:
    command = list(args.cmd)
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        return _error("give the command to run after --")
    try:
        with measure.exclusive(pathlib.Path(args.lock), args.lock_timeout):
            return subprocess.run(command, check=False).returncode
    except TimeoutError as error:
        print(f"bb: {error}", file=sys.stderr)
        return FAIL
    except FileNotFoundError:
        return _error(f"`{command[0]}` is not installed or not on PATH")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bb", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    m = sub.add_parser("measure", help="play candidate and reference on the same seeds")
    m.add_argument("--adapter", required=True, help="path/to/file.py:function")
    for label in (CANDIDATE, REFERENCE):
        group = m.add_mutually_exclusive_group(required=True)
        group.add_argument(f"--{label}-url", help=f"{label} already running at this URL")
        group.add_argument(f"--{label}-dir", help=f"build {label} from this folder's Dockerfile")
    m.add_argument("--ready-path", required=True, help="path that answers 200 when ready")
    m.add_argument(
        "--ready-timeout",
        type=float,
        default=READY_TIMEOUT_S,
        help="seconds a service may take to answer its ready path",
    )
    m.add_argument("--revision", required=True, help="the candidate's full commit id")
    m.add_argument("--reference-label", default=REFERENCE, help="names the verdict file")
    m.add_argument(
        "--require",
        choices=[r.value for r in verdict.Requirement],
        default=verdict.Requirement.SUPERIOR.value,
        help="superior: must beat the reference; noninferior: must not lose more than 1%%",
    )
    m.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    m.add_argument("--profiles", help="comma-separated run profiles, taken in turn")
    m.add_argument("--out", required=True, help="folder for the verdict file")
    m.add_argument("--lock", help="lock file shared by every heavy run on this machine")
    m.add_argument("--lock-timeout", type=float, default=measure.DEFAULT_LOCK_TIMEOUT_S)
    m.set_defaults(func=cmd_measure)

    g = sub.add_parser("gate", help="pass only if every verdict allows this revision")
    g.add_argument("verdicts", nargs="+", help="verdict files")
    g.add_argument("--revision", required=True)
    g.set_defaults(func=cmd_gate)

    d = sub.add_parser("mandates", help="check mandates are generic and complete")
    d.add_argument("folder")
    d.add_argument("--vocabulary", required=True, help="the track's vocabulary.json")
    d.add_argument("--words", help="a JSON list of plain words the mandates must not use")
    d.set_defaults(func=cmd_mandates)

    i = sub.add_parser("isolation", help="check seats start without your own setup")
    i.add_argument("--claude-home", required=True, help="the seats' CLAUDE_CONFIG_DIR")
    i.add_argument("--codex-home", required=True, help="the seats' CODEX_HOME")
    i.add_argument("--workspace", required=True, help="the folder the seats work in")
    i.add_argument("--after-run", action="store_true", help="also check where sessions went")
    i.add_argument("--own-claude-home", default="~/.claude")
    i.add_argument("--own-codex-home", default="~/.codex")
    i.set_defaults(func=cmd_isolation)

    lk = sub.add_parser("locked", help="run a command under the shared heavy-run lock")
    lk.add_argument("--lock", required=True, help="lock file shared by every heavy run")
    lk.add_argument("--lock-timeout", type=float, default=measure.DEFAULT_LOCK_TIMEOUT_S)
    lk.add_argument("cmd", nargs=argparse.REMAINDER, help="-- command and its arguments")
    lk.set_defaults(func=cmd_locked)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
