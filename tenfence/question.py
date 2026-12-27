"""Checks a question, puts it in standard form and reads it back in English."""

import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from tenfence.settings import Stop


class BadQuestion(Exception):
    """The question breaks the format, and problems lists every reason."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Start:
    """The start event, which is the earliest dated row that matches."""

    kind: str  # "drug" or "diagnosis"
    name: str  # a generic drug name or a code
    min_age: int | None = None
    max_age: int | None = None
    on_or_after: date | None = None
    before: date | None = None


@dataclass(frozen=True)
class PatientRule:
    """Facts about the patient that never change."""

    sex: str | None = None
    race: str | None = None
    ethnicity: str | None = None


@dataclass(frozen=True)
class Has:
    """One has block, where every condition applies to the same row."""

    kind: str  # "diagnosis", "drug" or "lab"
    names: tuple[str, ...]  # any one of these, in sorted order
    above: float | None = None
    at_least: float | None = None
    below: float | None = None
    at_most: float | None = None
    when: str = "any"
    within_days: int | None = None
    min_age: int | None = None
    max_age: int | None = None
    min_times: int = 1
    absent: bool = False


@dataclass(frozen=True)
class Question:
    """A checked question, in standard form."""

    start: Start | None = None
    patient: PatientRule | None = None
    has: tuple[Has, ...] = ()


def read_file(path: Path) -> dict:
    """Read a question file, before any check on what it asks."""
    try:
        return tomllib.loads(path.read_text("utf-8"))
    except OSError:
        raise Stop(f"Can't open the question file {path}.")
    except ValueError:  # covers bad TOML and bad UTF-8
        raise Stop(f"{path} is not a valid TOML file.")


def parse(raw: dict, dates_shifted: bool) -> Question:
    """Check a question and return it in standard form, or raise BadQuestion."""
    raise NotImplementedError


def key(question: Question) -> str:
    """Return the same text for two questions that mean the same thing."""
    raise NotImplementedError


def english(question: Question) -> str:
    """Return the question as one English sentence, with names from the rule files only."""
    raise NotImplementedError
