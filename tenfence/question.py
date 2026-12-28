"""Checks a question, puts it in standard form and reads it back in English."""

import json
import re
import tomllib
from dataclasses import dataclass, fields
from datetime import date
from pathlib import Path

from tenfence.settings import AGE_SCORES, CODE_SHAPES, Stop, rule_rows

DIAGNOSES = {row["code"]: row["name"] for row in rule_rows("diagnoses.csv")}
GENERICS = {name for row in rule_rows("drugs.csv") for name in row["generic"].split("|")}
LABS = {row["code"]: row for row in rule_rows("units.csv")}
TEXTS = {(row["code"], row["value"]) for row in rule_rows("texts.csv")}
LAB_NAMES = {row["code"]: row["name"] for row in rule_rows("units.csv") + rule_rows("texts.csv")}

SEXES = {"F": "female", "M": "male"}
RACES = ("asian", "black", "hawaiian", "native", "other", "white")
ETHNICITIES = ("hispanic", "nonhispanic")
WHEN = {
    "any": "on any date",
    "before": "on an earlier day than the start",
    "on_or_before": "on the start day or earlier",
    "after": "on a later day than the start",
    "on_or_after": "on the start day or later",
}
LIMITS = {"above": "above", "at_least": "at or above", "below": "below", "at_most": "at or below"}
MAX_BLOCKS = 8
MAX_NAMES = 10


def lists() -> dict:
    """Return every name a question can use, for the page's form. All of it is from the rule files."""
    labs = []
    for code, name in LAB_NAMES.items():
        if code not in AGE_SCORES:
            unit = LABS[code]["unit"] if code in LABS else ""
            labs.append({"code": code, "name": name, "number": code in LABS,
                         "unit": "" if unit.startswith("{") else unit,
                         "texts": sorted(value for lab, value in TEXTS if lab == code)})
    return {"diagnosis": [{"code": code, "name": name} for code, name in DIAGNOSES.items()],
            "drug": [{"code": name, "name": name} for name in sorted(GENERICS)],
            "lab": labs, "sex": SEXES, "race": RACES, "ethnicity": ETHNICITIES}


class BadQuestion(Exception):
    """The question breaks the format, and problems lists every reason."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Start:
    """The start event, which is the earliest dated row that fits the name, the text and the limits."""

    kind: str  # "drug", "diagnosis" or "lab"
    names: tuple[str, ...]  # any one of these generic names or codes, in sorted order
    text: str | None = None  # this and the four limits are for a lab, as in Has
    above: float | None = None
    at_least: float | None = None
    below: float | None = None
    at_most: float | None = None
    min_age: int | None = None
    max_age: int | None = None
    on_or_after: date | None = None
    before: date | None = None


@dataclass(frozen=True)
class PatientRule:
    """Facts about the patient that never change."""

    sex: str | None = None
    race: str | None = None
    ethnicity: str | None = None


@dataclass(frozen=True)
class Has:
    """One has block, where every condition applies to the same row."""

    kind: str  # "diagnosis", "drug" or "lab"
    names: tuple[str, ...]  # any one of these, in sorted order
    text: str | None = None  # the field `is`, a name that Python keeps for itself
    above: float | None = None
    at_least: float | None = None
    below: float | None = None
    at_most: float | None = None
    when: str = "any"
    within_days: int | None = None
    min_age: int | None = None
    max_age: int | None = None
    min_times: int = 1
    absent: bool = False


@dataclass(frozen=True)
class Question:
    """A checked question, in standard form."""

    start: Start | None = None
    patient: PatientRule | None = None
    has: tuple[Has, ...] = ()


def read_file(path: Path) -> dict:
    """Read a question file, before any check on what it asks."""
    try:
        return tomllib.loads(path.read_text("utf-8"))
    except OSError:
        raise Stop(f"Can't open the question file {path}.")
    except ValueError:  # covers bad TOML and bad UTF-8
        raise Stop(f"{path} is not a valid TOML file.")


# One check per field. Each returns the value in standard form or raises Wrong.
# No check looks at the data, so a code that nobody has gets the same reply as a rare one.


class Wrong(Exception):
    """Says what a field allows, and never quotes what was typed."""


def whole(low: int, high: int):
    def check(value) -> int:
        # type() and not isinstance(), because Python counts true as the whole number 1.
        if type(value) is not int or not low <= value <= high:
            raise Wrong(f"must be a whole number from {low} to {high}")
        return value
    return check


def one_of(allowed):
    def check(value) -> str:
        if type(value) is not str or value not in allowed:
            raise Wrong(f"must be one of {', '.join(allowed)}")
        return value
    return check


def list_of(check_one):
    def check(value) -> tuple[str, ...]:
        names = value if type(value) is list else [value]
        if not 1 <= len(names) <= MAX_NAMES:
            raise Wrong(f"must hold 1 to {MAX_NAMES} names")
        return tuple(sorted({check_one(name) for name in names}))
    return check


def number(value) -> float:
    # The size limit also stops NaN and infinity, which both TOML and JSON let through.
    if type(value) not in (int, float) or not abs(value) < 1e12:
        raise Wrong("must be an ordinary number")
    return float(value) + 0.0  # adding 0 turns -0.0 into 0.0


def yes_or_no(value) -> bool:
    if type(value) is not bool:
        raise Wrong("must be true or false")
    return value


def day(value) -> date:
    if type(value) is str and re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:  # not a day in the calendar
            pass
    if type(value) is not date:  # TOML has real dates, and JSON has only text
        raise Wrong("must be a real date written as YYYY-MM-DD")
    return value


def code(kind: str, known, allowed: str):
    def check(value) -> str:
        if type(value) is not str or not (value in known or re.fullmatch(CODE_SHAPES[kind], value)):
            raise Wrong(f"must be {allowed}")
        return value
    return check


def text(value) -> str:
    if type(value) is not str:
        raise Wrong("must be text, in quotes")
    return value


drug = code("drug", GENERICS,
            "a generic name from rules/drugs.csv in small letters, or an RxNorm code in quotes")
diagnosis = code("diagnosis", (), "a SNOMED code of 6 to 18 digits, in quotes")
lab = code("lab", LABS, 'a lab code such as "4548-4", in quotes')
AGES = {"min_age": whole(0, 90), "max_age": whole(0, 90)}
RECORD_FIELDS = {"diagnosis": list_of(diagnosis), "drug": list_of(drug), "lab": list_of(lab),
                 "is": text, **dict.fromkeys(LIMITS, number)}
START_FIELDS = {**RECORD_FIELDS, **AGES, "on_or_after": day, "before": day}
PATIENT_FIELDS = {"sex": one_of(SEXES), "race": one_of(RACES), "ethnicity": one_of(ETHNICITIES)}
HAS_FIELDS = {
    **RECORD_FIELDS,
    "when": one_of(WHEN),
    "within_days": whole(1, 36500),
    **AGES,
    "min_times": whole(1, 1000),
    "absent": yes_or_no,
}


def parse(raw: dict, dates_shifted: bool) -> Question:
    """Check a question and return it in standard form, or raise BadQuestion."""
    if type(raw) is not dict or raw.keys() - {"start", "patient", "has"}:
        raise BadQuestion(["A question can hold only start, patient and has blocks"])
    if not any(raw.values()):
        raise BadQuestion(["A question needs at least one start, patient or has block"])
    problems = []
    start = patient = None
    if "start" in raw:
        start = parse_start(raw["start"], dates_shifted, problems)
    if "patient" in raw:
        patient = PatientRule(**read_block(raw["patient"], "patient", PATIENT_FIELDS, problems))
        if not raw["patient"]:
            problems.append(f"patient needs at least one of {', '.join(PATIENT_FIELDS)}")
    blocks = raw.get("has", [])
    if type(blocks) is not list or len(blocks) > MAX_BLOCKS:
        problems.append(f"has must be a list of at most {MAX_BLOCKS} blocks")
        blocks = []
    has = [parse_has(block, f"has[{i}]", "start" in raw, problems) for i, block in enumerate(blocks)]
    if problems:
        raise BadQuestion(problems)
    # Sorted by their text, so the order in the file doesn't matter. A repeated block counts once.
    return Question(start, patient, tuple(sorted(set(has), key=repr)))


def parse_start(block, dates_shifted: bool, problems: list[str]) -> Start | None:
    values = read_block(block, "start", START_FIELDS, problems)
    kind, names = parse_record(block, values, "start", problems)
    if dates_shifted and ("on_or_after" in values or "before" in values):
        problems.append("start can't use calendar dates, because this store has shifted dates. "
                        "Its owner can build it again with --no-shift")
    return Start(kind, names, **values) if kind else None


def parse_has(block, where: str, has_start: bool, problems: list[str]) -> Has | None:
    values = read_block(block, where, HAS_FIELDS, problems)
    kind, names = parse_record(block, values, where, problems)
    if values.get("when", "any") != "any" and not has_start:
        problems.append(f"{where}.when needs a start block to compare with")
    if "within_days" in values and values.get("when") not in ("after", "before"):
        problems.append(f'{where}.within_days needs when = "after" or "before"')
    return Has(kind, names, **values) if kind else None


def parse_record(block, values: dict, where: str, problems: list[str]) -> tuple[str | None, tuple]:
    """Take the kind and the names out of values, and check what may be asked about them."""
    kind = only_kind(block, values, where, ("diagnosis", "drug", "lab"), problems)
    if not kind:
        return None, ()
    names = values.pop(kind)
    if set(names) & set(AGE_SCORES):
        problems.append(f"{where}.lab can't be QALY or DALY, because they add up to the patient's age")
    if LIMITS.keys() & values.keys():
        if kind != "lab":
            problems.append(f"{where} can compare numbers only for a lab")
        elif not all(name in LABS for name in names):
            problems.append(f"{where}.lab has no row in rules/units.csv, "
                            "so it can't be compared with a number")
        elif len({LABS[name]["unit"] for name in names}) > 1:
            problems.append(f"{where}.lab mixes units, so one number can't fit every lab in it")
    if "is" in values:
        values["text"] = values.pop("is")
        if kind != "lab" or not all((name, values["text"]) in TEXTS for name in names):
            problems.append(f"{where}.is isn't a value of this lab in rules/texts.csv")
    return kind, names


def check_room(values: dict, where: str, problems: list[str]) -> None:
    """Say when two limits leave no value that could fit both."""
    if values.get("min_age", 0) > values.get("max_age", 90):
        problems.append(f"{where}.min_age is above max_age, so nobody can fit")
    if "on_or_after" in values and "before" in values and values["on_or_after"] >= values["before"]:
        problems.append(f"{where}.before leaves no day for on_or_after")
    for low in ("above", "at_least"):
        for high in ("below", "at_most"):
            if low in values and high in values:
                both_included = (low, high) == ("at_least", "at_most")
                if values[low] > values[high] or values[low] == values[high] and not both_included:
                    problems.append(f"{where}.{low} leaves no number for {high}")


def read_block(block, where: str, checks: dict, problems: list[str]) -> dict:
    """Run each field through its own check, and return the ones that pass."""
    if type(block) is not dict:
        problems.append(f"{where} must be a block of named fields")
        return {}
    if block.keys() - checks.keys():
        problems.append(f"{where} has an unknown field. It can have {', '.join(checks)}")
    values = {}
    for name, check in checks.items():
        if name in block:
            try:
                values[name] = check(block[name])
            except Wrong as error:
                problems.append(f"{where}.{name} {error}")
    check_room(values, where, problems)
    return values


def only_kind(block, values: dict, where: str, kinds: tuple[str, ...], problems: list[str]) -> str | None:
    """Return the one kind of record that a block asks about, if its name passed its check."""
    asked = [kind for kind in kinds if type(block) is dict and kind in block]
    if len(asked) != 1:
        problems.append(f"{where} needs exactly one {', '.join(kinds[:-1])} or {kinds[-1]}")
        return None
    return asked[0] if asked[0] in values else None


def key(question: Question) -> str:
    """Return the same text for questions that differ only in order, repeats or defaults written out."""
    # Leave out fields at their default, so adding a new field later keeps the old keys.
    def filled(block):
        return {field.name: getattr(block, field.name) for field in fields(block)
                if getattr(block, field.name) != field.default}

    blocks = {"start": question.start and filled(question.start),
              "patient": question.patient and filled(question.patient),
              "has": [filled(has) for has in question.has]}
    return json.dumps(blocks, default=str)  # str() writes a date as YYYY-MM-DD


def english(question: Question) -> str:
    """Return the question as one English sentence, with names from the rule files only."""
    parts = []
    if question.start:
        parts.append(start_text(question.start))
    if question.patient:
        parts.append(patient_text(question.patient))
    parts += [has_text(has) for has in question.has]
    if len(parts) > 2:
        parts = [", ".join(parts[:-1]) + ",", parts[-1]]  # a comma before the last "and"
    return f"Patients who {' and '.join(parts)}."


def start_text(start: Start) -> str:
    names = names_text(start)
    if start.kind == "lab":
        text = f"had a first {names} result{result_text(start)}"
    else:
        text = f"{'started' if start.kind == 'drug' else 'were first diagnosed with'} {names}"
    text += age_text(start)
    if start.on_or_after:
        text += f" on or after {start.on_or_after}"
    if start.before:
        text += f"{' and' if start.on_or_after else ''} before {start.before}"
    return text


def patient_text(patient: PatientRule) -> str:
    words = [SEXES.get(patient.sex), patient.race and f"of race {patient.race}",
             patient.ethnicity and f"of ethnicity {patient.ethnicity}"]
    return "are " + " and ".join(word for word in words if word)


def has_text(has: Has) -> str:
    names = names_text(has)
    if has.kind == "lab":
        text = f"at least 1 {names} result" if has.min_times == 1 else f"{names} results"
        text += result_text(has)
    elif has.kind == "drug":
        text = f"a prescription for {names}"
    else:
        text = names
    text += age_text(has)
    if has.min_times > 1:
        text += f" on at least {has.min_times} different dates"
    if has.min_times == 1 or has.when != "any":
        text += f" {WHEN[has.when]}"
    if has.within_days:
        text += f" and within {has.within_days} day{'s' if has.within_days > 1 else ''} of it"
    return ("do not have " if has.absent else "have ") + text


def result_text(block: Start | Has) -> str:
    text = f' of "{block.text}"' if block.text else ""
    limits = [f"{words} {number_text(getattr(block, field))}"
              for field, words in LIMITS.items() if getattr(block, field) is not None]
    if limits:
        unit = LABS[block.names[0]]["unit"]
        # A unit such as {score} is only a label for a plain count.
        text += f" {' and '.join(limits)}" + ("" if unit.startswith("{") else f" {unit}")
    return text


def age_text(block: Start | Has) -> str:
    if block.min_age is None and block.max_age is None:
        return ""
    if block.max_age is None:
        return f" at age {block.min_age} or over"
    if block.min_age is None:
        return f" at age {block.max_age} or under"
    return f" at age {block.min_age} to {block.max_age}"


def names_text(block: Start | Has) -> str:
    def words(name: str) -> str:
        if block.kind == "diagnosis":
            return f"{DIAGNOSES[name]} ({name})" if name in DIAGNOSES else f"diagnosis code {name}"
        if block.kind == "lab":
            return LAB_NAMES.get(name, f"lab code {name}")
        return name if name in GENERICS else f"RxNorm code {name}"
    return " or ".join(words(name) for name in block.names)


def number_text(value: float) -> str:
    return repr(value).removesuffix(".0")  # 6.0 reads as 6, and no digit is rounded away
