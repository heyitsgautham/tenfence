"""Reads rules/settings.toml, and holds the paths and the safe error that every file shares."""

import csv
import tomllib
from dataclasses import dataclass
from pathlib import Path

PACKAGE = Path(__file__).parent
RULES = PACKAGE / "rules"
REPO = PACKAGE.parent
QUESTIONS = REPO / "questions"

# The key and the ledger sit beside the store, so the guard remembers its answers from any folder.
PRIVATE = ".tenfence"

# What each kind of code looks like: SNOMED for diagnoses, RxNorm for drugs, LOINC or SNOMED for labs.
CODE_SHAPES = {"diagnosis": "[0-9]{6,18}", "drug": "[0-9]{1,7}", "lab": "[0-9]{1,7}-[0-9]|[0-9]{6,18}"}

# Years lived in health and years lost. In one visit they add up to about the patient's age, so
# they would undo our cap at 90.
AGE_SCORES = ("DALY", "QALY")


# An ID number this long can't be a code by chance. A shorter one can, such as patient 5640.
LONG_NUMBER = 6

MAX_MIN_COUNT = 32_767  # the guard counts up to this limit in 16-bit numbers


def key_path(out: Path) -> Path:
    return out.resolve().parent / PRIVATE / "key"


def ledger_path(out: Path) -> Path:
    return out.resolve().parent / PRIVATE / "ledger.db"


class Stop(Exception):
    """Ends the command with a message for the user, so the message must never hold raw data."""


@dataclass(frozen=True)
class Settings:
    """The limits from rules/settings.toml."""

    min_count: int
    max_answers: int
    max_refusals: int
    min_reply_seconds: float = 0


def load_settings(path: Path = RULES / "settings.toml") -> Settings:
    """Read the limits, and stop if one is missing, unknown or out of range."""
    try:
        values = tomllib.loads(path.read_text("utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise Stop(f"{path.name} is not valid TOML: {error}")
    names = Settings.__dataclass_fields__.keys()
    if values.keys() != names:
        raise Stop(f"{path.name} must set exactly these: {', '.join(names)}.")
    seconds = values["min_reply_seconds"]
    if type(seconds) not in (int, float) or not 0 <= seconds <= 60:  # this also stops nan
        raise Stop(f"min_reply_seconds in {path.name} must be a number from 0 to 60.")
    for name in names - {"min_reply_seconds"}:
        value = values[name]
        # type() and not isinstance(), because Python counts true as the whole number 1.
        if type(value) is not int or value < 1:
            raise Stop(f"{name} in {path.name} must be a whole number above 0.")
    if values["min_count"] > MAX_MIN_COUNT:
        raise Stop(f"min_count in {path.name} must be {MAX_MIN_COUNT:,} or less.")
    return Settings(**values)


def rule_rows(name: str) -> list[dict[str, str]]:
    """Read one shipped rule file, such as units.csv, as a list of rows."""
    with open(RULES / name, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def shipped_codes() -> set[str]:
    """Return every diagnosis, lab and drug code in our own rule files."""
    codes = {row["code"] for name in ("diagnoses.csv", "units.csv", "texts.csv") for row in rule_rows(name)}
    return codes | {row["word"] for row in rule_rows("drugs.csv") if row["word"].isdigit()}
