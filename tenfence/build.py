"""Runs the pipeline from the raw folder to a published store."""

from datetime import date
from pathlib import Path

from tenfence.report import Balance
from tenfence.settings import Settings


def build(
    data: Path, out: Path, key_path: Path, as_of: date, shift: bool, settings: Settings
) -> dict[str, Balance]:
    """Build the store in a temporary folder beside out, and swap it in if every check passes.

    The steps are load, clean, balance, hide, write the report, scan, and the date shift check.
    A failed check raises Stop and leaves the old out folder as it was.
    """
    raise NotImplementedError
