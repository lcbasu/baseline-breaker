import pathlib

import pytest

from baseline_breaker import adapter


def test_parse_spec() -> None:
    assert adapter.parse_spec("a/b/play.py:run") == (pathlib.Path("a/b/play.py"), "run")


@pytest.mark.parametrize(
    "spec", ["play.py", "play.py:", ":run", "play.py:not-a-name", "play.txt:run"]
)
def test_parse_spec_rejects(spec: str) -> None:
    with pytest.raises(ValueError, match="adapter"):
        adapter.parse_spec(spec)


def test_load_imports_the_function_and_its_neighbours(tmp_path: pathlib.Path) -> None:
    (tmp_path / "helper_for_adapter_test.py").write_text("VALUE = 41\n")
    (tmp_path / "play.py").write_text(
        "import helper_for_adapter_test\n"
        "def play(url, seed, profile):\n"
        "    return {'loss': helper_for_adapter_test.VALUE + seed, 'slowest_s': 0.0}\n"
    )
    play = adapter.load(f"{tmp_path / 'play.py'}:play")
    assert play("http://x", 1, None) == {"loss": 42, "slowest_s": 0.0}


def test_load_missing_file(tmp_path: pathlib.Path) -> None:
    with pytest.raises(FileNotFoundError, match="does not exist"):
        adapter.load(f"{tmp_path / 'nope.py'}:play")


def test_load_missing_function(tmp_path: pathlib.Path) -> None:
    (tmp_path / "play.py").write_text("NOT_A_FUNCTION = 1\n")
    with pytest.raises(AttributeError, match="no function `play`"):
        adapter.load(f"{tmp_path / 'play.py'}:play")
    with pytest.raises(AttributeError, match="no function `NOT_A_FUNCTION`"):
        adapter.load(f"{tmp_path / 'play.py'}:NOT_A_FUNCTION")
