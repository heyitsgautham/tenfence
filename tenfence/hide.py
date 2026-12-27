"""Swaps identifiers for made-up IDs, works out ages, shifts dates and writes the store."""

from pathlib import Path

from tenfence.settings import Settings


def read_key(path: Path) -> bytes:
    """Read the secret key, or make and save a new one on first use."""
    raise NotImplementedError


def made_up_id(key: bytes, kind: str, raw: str) -> str:
    """Return the made-up ID for one raw ID, such as P-1f2e... for kind "patient"."""
    raise NotImplementedError


def hide(
    con, key: bytes, dataset_id: str, shift: bool, settings: Settings, store_path: Path
) -> None:
    """Make schema "truth" in memory, with made-up IDs and true dates, and write the store."""
    raise NotImplementedError
