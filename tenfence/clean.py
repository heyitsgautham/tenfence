"""The ordered cleaning rules for each file, and the log of every row they touch."""

from datetime import date

from tenfence.settings import Settings


def clean(con, settings: Settings, as_of: date) -> None:
    """Make the clean_* tables, with raw IDs and true dates, and the row_log table."""
    raise NotImplementedError
