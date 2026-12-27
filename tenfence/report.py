"""Checks that every row is accounted for, and writes report.md and row_log.csv."""

from dataclasses import dataclass
from pathlib import Path

from tenfence.ledger import Reply
from tenfence.load import FileCount


@dataclass(frozen=True)
class Balance:
    """Where the rows of one file went, so read = kept + removed + rejected."""

    read: int  # includes unreadable lines
    kept: int
    removed: int
    rejected: int  # includes unreadable lines


def balance(con, counts: dict[str, FileCount]) -> dict[str, Balance]:
    """Count the rows per file, and raise Stop if a file does not add up."""
    raise NotImplementedError


def table(balances: dict[str, Balance]) -> str:
    """Return the row table that `run` prints."""
    raise NotImplementedError


def write(
    con, counts: dict[str, FileCount], balances: dict[str, Balance], folder: Path
) -> list[Path]:
    """Write report.md and row_log.csv into folder, and return their paths for the scan."""
    raise NotImplementedError


def add_reply(folder: Path, reply: Reply) -> None:
    """Add the research question and its reply to the end of report.md."""
    raise NotImplementedError
