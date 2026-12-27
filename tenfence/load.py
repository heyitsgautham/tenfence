"""Reads the four raw files as text and lists the lines that can't be read."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FileCount:
    """What was found in one raw file."""

    rows: int  # readable rows only
    unreadable: list[int]  # physical line numbers
    extra_columns: int


def load(con, folder: Path) -> dict[str, FileCount]:
    """Fill raw_patients, raw_conditions, raw_medications and raw_observations, each with "row"."""
    raise NotImplementedError
