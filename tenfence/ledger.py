"""Remembers each study's questions, and ties counting and the guard together."""

from dataclasses import dataclass
from pathlib import Path

from tenfence.guard import Finding
from tenfence.settings import Settings


@dataclass(frozen=True)
class Reply:
    """What a researcher sees."""

    status: str  # "answered", "refused" or "closed"
    count: int | None
    question: str
    message: str | None  # None when answered
    answers_left: int


def ask(raw: dict, con, study: str, ledger_path: Path, settings: Settings) -> Reply:
    """Answer or refuse one question, and save the result before replying."""
    raise NotImplementedError


def explain(
    raw: dict, con, study: str, ledger_path: Path, settings: Settings
) -> Finding | None:
    """Work out again why a question was refused, for the owner only, and save nothing."""
    raise NotImplementedError
