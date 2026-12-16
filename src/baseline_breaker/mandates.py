"""Check that mandates describe a factory, not the problem it is solving.

Two scans. The first is the event's own: identifier-shaped tokens matched against the
track's `vocabulary.json`. The token shapes below are copied from the event kit's
`harness/vocabulary.py` (band-ai/starfield-buildathon-2026, Apache-2.0) so this check
finds exactly what the organizers' check finds. The second is stricter and ours: plain
domain words that would tell a reader which problem the factory is solving even though
the event's scan lets them through.
"""

from __future__ import annotations

import json
import pathlib
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

SHAPES = (
    ("endpoint", re.compile(r"(?<![a-z0-9_])/[a-z][a-z0-9_]*(?:[/-][a-z0-9_{}]+)*")),
    ("identifier", re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")),
    ("test id", re.compile(r"\b[a-z][a-z0-9]*(?:-[a-z0-9]+)+\b")),
)
REQUIRED_FIELDS = ("Harness", "Model", "Effort")
MIN_MANDATES = 3


@dataclass(frozen=True)
class Problem:
    file: str
    line: int
    message: str

    def __str__(self) -> str:
        return (
            f"{self.file}:{self.line}: {self.message}"
            if self.line
            else f"{self.file}: {self.message}"
        )


def terms_in(text: str) -> Iterator[tuple[str, str]]:
    """(kind, term) for every identifier-shaped token in `text`, lowercased."""
    lowered = text.lower()
    for kind, pattern in SHAPES:
        for term in pattern.findall(lowered):
            yield kind, term


def load_terms(path: pathlib.Path) -> frozenset[str]:
    """A JSON list of strings, lowercased. Anything else is rejected, not guessed at."""
    data = json.loads(path.read_text())
    if not isinstance(data, list) or not all(isinstance(t, str) and t for t in data):
        raise ValueError(f"{path} must be a JSON list of non-empty strings")
    return frozenset(t.lower() for t in data)


def _field_present(text: str, field: str) -> bool:
    # The same pattern the event's check uses: a `Field:` line with a value after it.
    return re.search(rf"(?im)^[-*_ \t]*{field}[*_ \t]*:[*_ \t]*[^*_\s]", text) is not None


def _word_pattern(word: str) -> re.Pattern[str]:
    # Anchored at a word start only, so a stem also finds its longer forms: `fleet`
    # finds "fleets". A multi-word entry matches its exact phrase.
    return re.compile(rf"\b{re.escape(word)}", re.IGNORECASE)


def lint_text(
    name: str, text: str, vocabulary: frozenset[str], words: Iterable[str]
) -> list[Problem]:
    problems = [
        Problem(name, 0, f"no `{field}:` line; start the mandate with what the seat runs")
        for field in REQUIRED_FIELDS
        if not _field_present(text, field)
    ]
    patterns = [(word, _word_pattern(word)) for word in sorted(words)]
    for number, line in enumerate(text.splitlines(), 1):
        for kind, term in sorted(set(terms_in(line))):
            if term in vocabulary:
                problems.append(
                    Problem(
                        name, number, f"names the track's {kind} `{term}`; move it to the dispatch"
                    )
                )
        for word, pattern in patterns:
            if pattern.search(line):
                problems.append(
                    Problem(
                        name, number, f"uses the track word `{word}`; describe the factory instead"
                    )
                )
    return problems


def lint_folder(
    folder: pathlib.Path, vocabulary: frozenset[str], words: frozenset[str]
) -> list[Problem]:
    """Every problem with the mandates in `folder`; empty means they are generic."""
    if not folder.is_dir():
        return [Problem(str(folder), 0, "is not a folder of mandates")]
    files = sorted(folder.glob("*.md"))
    problems = []
    if len(files) < MIN_MANDATES:
        problems.append(
            Problem(
                str(folder), 0, f"{len(files)} mandate(s); at least {MIN_MANDATES} seats are needed"
            )
        )
    for path in files:
        problems += lint_text(path.name, path.read_text(), vocabulary, words)
    return problems
