"""Feeds bad inputs to the pipeline and the guard, and records what each one does."""

from dataclasses import dataclass

from tenfence.settings import Settings


@dataclass(frozen=True)
class Case:
    """One bad input and its result."""

    bad_input: str
    expected: str
    actual: str
    passed: bool


def run_cases(settings: Settings) -> list[Case]:
    """Try every bad input on made-up folders, and return the results in order."""
    raise NotImplementedError
