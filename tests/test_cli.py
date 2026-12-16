import json
import pathlib
import subprocess
import sys

import pytest

from baseline_breaker import cli, verdict
from tests import toy_world

ROOT = pathlib.Path(__file__).resolve().parents[1]
ADAPTER = f"{ROOT / 'tests' / 'toy_world.py'}:play"
REVISION = "e" * 40


def measure(
    tmp_path: pathlib.Path, candidate: toy_world.Policy, *extra: str
) -> tuple[int, pathlib.Path]:
    out = tmp_path / "verdicts"
    with toy_world.serve(toy_world.in_order) as reference, toy_world.serve(candidate) as url:
        code = cli.main(
            [
                "measure", "--adapter", ADAPTER,
                "--candidate-url", url, "--reference-url", reference,
                "--ready-path", "/ready", "--revision", REVISION,
                "--samples", "8", "--profiles", "calm,busy",
                "--out", str(out), "--lock", str(tmp_path / "heavy.lock"),
                *extra,
            ]
        )  # fmt: skip
    return code, out / verdict.file_name(REVISION, "reference")


def test_measure_allows_a_better_policy_and_gate_passes(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, path = measure(tmp_path, toy_world.heaviest)
    assert code == cli.PASS
    document = json.loads(path.read_text())
    assert document["verdict"] == "allow"
    assert document["summary"]["wins"] == 8
    assert {s["profile"] for s in document["samples"]} == {"calm", "busy"}
    assert "verdict: allow" in capsys.readouterr().out
    assert cli.main(["gate", str(path), "--revision", REVISION]) == cli.PASS


def test_measure_blocks_a_worse_policy(tmp_path: pathlib.Path) -> None:
    code, path = measure(tmp_path, toy_world.lightest)
    assert code == cli.FAIL
    assert json.loads(path.read_text())["verdict"] == "block"
    assert cli.main(["gate", str(path), "--revision", REVISION]) == cli.FAIL


def test_measure_blocks_a_policy_that_breaks_a_rule(tmp_path: pathlib.Path) -> None:
    code, path = measure(tmp_path, toy_world.invalid)
    assert code == cli.FAIL
    checks = {c["name"]: c for c in json.loads(path.read_text())["checks"]}
    assert not checks["candidate_not_broken"]["passed"]
    assert "broke a rule" in checks["candidate_not_broken"]["detail"]


def test_measure_non_inferiority_allows_the_same_policy(tmp_path: pathlib.Path) -> None:
    code, _ = measure(tmp_path, toy_world.in_order, "--require", "noninferior")
    assert code == cli.PASS


def test_measure_fails_cleanly_when_a_url_service_is_down(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(
        [
            "measure", "--adapter", ADAPTER,
            "--candidate-url", "http://127.0.0.1:9", "--reference-url", "http://127.0.0.1:9",
            "--ready-path", "/ready", "--revision", REVISION, "--out", str(tmp_path),
            "--ready-timeout", "0.5",
        ]
    )  # fmt: skip
    assert code == cli.FAIL
    assert "did not answer 200" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"--samples": "3"}, "below the 8 pairs"),
        ({"--ready-path": "ready"}, "must start with /"),
        ({"--ready-timeout": "0"}, "above 0 seconds"),
        ({"--revision": "abc"}, "full commit id"),
        ({"--reference-label": "Bad"}, "lowercase"),
        ({"--profiles": "a,,b"}, "comma-separated"),
        ({"--adapter": "nope.py:play"}, "does not exist"),
    ],
)
def test_measure_usage_errors(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], change: dict[str, str], message: str
) -> None:
    options = {
        "--adapter": ADAPTER, "--candidate-url": "http://127.0.0.1:9",
        "--reference-url": "http://127.0.0.1:9", "--ready-path": "/ready",
        "--revision": REVISION, "--out": str(tmp_path),
    }  # fmt: skip
    options.update(change)
    argv = ["measure"] + [part for pair in options.items() for part in pair]
    assert cli.main(argv) == cli.USAGE
    assert message in capsys.readouterr().err


def test_an_adapter_that_fails_to_import_is_a_usage_error(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = tmp_path / "broken.py"
    broken.write_text("def play(:\n")
    code = cli.main(
        [
            "measure", "--adapter", f"{broken}:play",
            "--candidate-url", "http://127.0.0.1:9", "--reference-url", "http://127.0.0.1:9",
            "--ready-path", "/ready", "--revision", REVISION, "--out", str(tmp_path),
        ]
    )  # fmt: skip
    assert code == cli.USAGE
    assert "failed to import: SyntaxError" in capsys.readouterr().err


def test_service_needs_a_url_or_a_folder() -> None:
    with pytest.raises(ValueError, match="--candidate-url or --candidate-dir"):
        cli._service("candidate", None, None, "/ready")
    docker = cli._service("candidate", None, "stage-1", "/ready", 5.0)
    assert docker.label == "candidate"


def test_gate_rejects_a_short_revision(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["gate", "x.json", "--revision", "abc"]) == cli.USAGE
    assert "full commit id" in capsys.readouterr().err


def test_mandates_command(capsys: pytest.CaptureFixture[str]) -> None:
    vocabulary = str(ROOT / "tests" / "fixtures" / "kit" / "exposure" / "vocabulary.json")
    words = str(ROOT / "config" / "track-words.json")
    assert (
        cli.main(["mandates", str(ROOT / "mandates"), "--vocabulary", vocabulary, "--words", words])
        == cli.PASS
    )
    assert "ok: mandates are generic" in capsys.readouterr().out
    assert (
        cli.main(["mandates", str(ROOT / "mandates"), "--vocabulary", "missing.json"]) == cli.USAGE
    )


def test_mandates_command_reports_problems(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    vocabulary = tmp_path / "v.json"
    vocabulary.write_text("[]")
    assert cli.main(["mandates", str(tmp_path), "--vocabulary", str(vocabulary)]) == cli.FAIL
    assert "1 problem(s)" in capsys.readouterr().out


def test_isolation_command(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    for name in ("claude", "codex", "work", "own-claude", "own-codex"):
        (tmp_path / name).mkdir()
    base = [
        "isolation",
        "--claude-home", str(tmp_path / "claude"),
        "--codex-home", str(tmp_path / "codex"),
        "--workspace", str(tmp_path / "work"),
    ]  # fmt: skip
    assert cli.main(base) == cli.PASS
    assert "ok: seats start clean" in capsys.readouterr().out
    after = [*base, "--after-run", "--own-claude-home", str(tmp_path / "own-claude"),
             "--own-codex-home", str(tmp_path / "own-codex")]  # fmt: skip
    assert cli.main(after) == cli.FAIL
    assert "no seat used it" in capsys.readouterr().out


def test_locked_runs_the_command_and_returns_its_code(tmp_path: pathlib.Path) -> None:
    lock = str(tmp_path / "heavy.lock")
    assert cli.main(["locked", "--lock", lock, "--", "true"]) == 0
    assert cli.main(["locked", "--lock", lock, "--", "false"]) == 1
    assert cli.main(["locked", "--lock", lock, "--"]) == cli.USAGE
    assert cli.main(["locked", "--lock", lock, "--", "definitely-not-a-program-bb"]) == cli.USAGE


def test_module_entry_point_runs_without_an_install() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "baseline_breaker", "--help"],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT / "src",
    )
    assert done.returncode == 0
    assert "measure" in done.stdout
