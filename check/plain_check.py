"""Answers the research question a second way, sharing no code with tenfence."""

from datetime import date
from pathlib import Path


def check(folder: Path, as_of: date) -> tuple[int, dict[str, int]]:
    """Return the number of patients and the number of data lines in each file."""
    raise NotImplementedError
