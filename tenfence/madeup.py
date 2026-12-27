"""Writes folders of made-up patients in the raw file format."""

from pathlib import Path


def edge_people(folder: Path) -> None:
    """Write the 26 people who each test one rule of the research question."""
    raise NotImplementedError


def hero_people(folder: Path) -> None:
    """Write people on whom the hero attack leaves exactly one person."""
    raise NotImplementedError


def random_people(folder: Path, seed: int, patients: int) -> None:
    """Write random people, the same ones each time for the same seed."""
    raise NotImplementedError
