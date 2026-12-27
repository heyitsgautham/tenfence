"""Runs the hero attack twice, against the simple under-10 rule and against Tenfence."""

from pathlib import Path

from tenfence.settings import Settings


def attack(store_folder: Path | None, settings: Settings) -> dict:
    """Return every step of both runs as JSON-ready data, using made-up patients by default."""
    raise NotImplementedError


def as_text(steps: dict) -> str:
    """Return the attack steps as text for the terminal."""
    raise NotImplementedError
