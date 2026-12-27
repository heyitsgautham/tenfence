"""Searches everything we publish for raw identifiers."""

from pathlib import Path


def scan(con, store_path: Path, text_files: list[Path]) -> list[str]:
    """Return the places that hold a raw identifier, so an empty list is good."""
    raise NotImplementedError
