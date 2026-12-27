"""Reads rules/settings.toml, and holds the paths and the safe error that every file shares."""

import csv
import tomllib
from dataclasses import dataclass
from pathlib import Path

PACKAGE = Path(__file__).parent
RULES = PACKAGE / "rules"
REPO = PACKAGE.parent
QUESTIONS = REPO / "questions"

# These sit in the folder you run the command from, like out/.
KEY = Path(".tenfence/key")
LEDGER = Path(".tenfence/ledger.db")

# What each kind of code looks like: SNOMED for diagnoses, RxNorm for drugs, LOINC or SNOMED for labs.
CODE_SHAPES = {"diagnosis": "[0-9]{6,18}", "drug": "[0-9]{1,7}", "lab": "[0-9]{1,7}-[0-9]|[0-9]{6,18}"}


class Stop(Exception):
    """Ends the command with a message for the user, so the message must never hold raw data."""


@dataclass(frozen=True)
class Settings:
    """The three limits from rules/settings.toml."""

    min_count: int
    max_answers: int
    max_refusals: int


def load_settings(path: Path = RULES / "settings.toml") -> Settings:
    """Read the limits, and stop if one is missing, unknown or not a whole number above 0."""
    try:
        values = tomllib.loads(path.read_text("utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise Stop(f"{path.name} is not valid TOML: {error}")
    names = Settings.__dataclass_fields__.keys()
    if values.keys() != names:
        raise Stop(f"{path.name} must set exactly these: {', '.join(names)}.")
    for name, value in values.items():
        # type() and not isinstance(), because Python counts true as the whole number 1.
        if type(value) is not int or value < 1:
            raise Stop(f"{name} in {path.name} must be a whole number above 0.")
    return Settings(**values)


def rule_rows(name: str) -> list[dict[str, str]]:
    """Read one shipped rule file, such as units.csv, as a list of rows."""
    with open(RULES / name, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))
