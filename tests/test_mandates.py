import pathlib

import pytest

from baseline_breaker import mandates

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = ROOT / "tests" / "fixtures" / "kit"
HEADER = "Harness: Claude Code\nModel: claude-sonnet-5-5\nEffort: high\n\n"
EXPECTED_SEATS = {"coordinator", "implementer", "spec-auditor", "reviewer", "measurer"}


def write(folder: pathlib.Path, name: str, body: str) -> None:
    (folder / f"{name}.md").write_text(body)


@pytest.mark.parametrize("track", ["exposure", "toy"])
def test_our_mandates_pass_the_event_scan_and_our_stricter_one(track: str) -> None:
    vocabulary = mandates.load_terms(KIT / track / "vocabulary.json")
    words = mandates.load_terms(ROOT / "config" / "track-words.json")
    assert [str(p) for p in mandates.lint_folder(ROOT / "mandates", vocabulary, words)] == []


def test_every_seat_has_a_mandate_named_after_it() -> None:
    assert {p.stem for p in (ROOT / "mandates").glob("*.md")} == EXPECTED_SEATS


def test_writer_and_independent_gates_are_on_different_model_families() -> None:
    def harness(seat: str) -> str:
        first = (ROOT / "mandates" / f"{seat}.md").read_text().splitlines()[0]
        return first.removeprefix("Harness:").strip()

    assert harness("implementer") == "Claude Code"
    assert harness("reviewer") == "Codex"
    assert harness("measurer") == "Codex"


def test_the_event_vocabulary_is_caught(tmp_path: pathlib.Path) -> None:
    for name in ("a", "b"):
        write(tmp_path, name, HEADER + "Say hello.\n")
    write(tmp_path, "c", HEADER + "Return validation_failed from /plans when it breaks.\n")
    problems = [
        str(p)
        for p in mandates.lint_folder(
            tmp_path, frozenset({"validation_failed", "/plans"}), frozenset()
        )
    ]
    assert problems == [
        "c.md:5: names the track's endpoint `/plans`; move it to the dispatch",
        "c.md:5: names the track's identifier `validation_failed`; move it to the dispatch",
    ]


def test_track_words_are_caught_by_stem_and_case(tmp_path: pathlib.Path) -> None:
    for name in ("a", "b"):
        write(tmp_path, name, HEADER + "Fine.\n")
    write(tmp_path, "c", HEADER + "Rank Advisories first.\nUse the pilot light.\n")
    problems = [
        str(p) for p in mandates.lint_folder(tmp_path, frozenset(), frozenset({"advisor", "lot"}))
    ]
    assert problems == ["c.md:5: uses the track word `advisor`; describe the factory instead"]


def test_missing_header_lines_and_too_few_mandates(tmp_path: pathlib.Path) -> None:
    write(tmp_path, "solo", "Model: x\n")
    problems = [str(p) for p in mandates.lint_folder(tmp_path, frozenset(), frozenset())]
    assert problems == [
        f"{tmp_path}: 1 mandate(s); at least 3 seats are needed",
        "solo.md: no `Harness:` line; start the mandate with what the seat runs",
        "solo.md: no `Effort:` line; start the mandate with what the seat runs",
    ]


def test_an_empty_header_value_does_not_count() -> None:
    problems = mandates.lint_text("x.md", "Harness:\nModel: m\nEffort: high\n", frozenset(), [])
    assert [p.message for p in problems] == [
        "no `Harness:` line; start the mandate with what the seat runs"
    ]


def test_not_a_folder(tmp_path: pathlib.Path) -> None:
    assert "is not a folder" in str(
        mandates.lint_folder(tmp_path / "nope", frozenset(), frozenset())[0]
    )


def test_load_terms_rejects_anything_but_a_list_of_strings(tmp_path: pathlib.Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"a": 1}')
    with pytest.raises(ValueError, match="JSON list"):
        mandates.load_terms(bad)
    bad.write_text('["ok", ""]')
    with pytest.raises(ValueError, match="JSON list"):
        mandates.load_terms(bad)
