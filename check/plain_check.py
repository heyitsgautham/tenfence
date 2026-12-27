"""Answers the research question a second way, sharing no code with tenfence.

It uses only the Python standard library, and one plain loop per file.
Run it alone with: python check/plain_check.py --data PATH
"""

import argparse
import csv
import re
import sys
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

DIABETES = "44054006"
HBA1C = "4548-4"

# Brands count too, because their tablets hold metformin even when the name doesn't say so.
METFORMIN = re.compile(
    r"\b(metformin|actoplus met|avandamet|fortamet|glucophage|glucovance|glumetza|invokamet"
    r"|janumet|jentadueto|kazano|kombiglyze|metaglip|prandimet|qternmet|riomet|segluromet"
    r"|synjardy|trijardy|xigduo)\b"
)

# ECG results are far longer than the csv module's usual limit. Windows allows no more than this.
csv.field_size_limit(2**31 - 1)


def read(folder: Path, name: str, columns: list[str], counts: dict[str, int]):
    """Yield the wanted columns of each readable row, and count every data line in the file."""
    counts[name] = 0
    # surrogateescape turns each bad byte into a character that can't be encoded again,
    # so one bad line can be found and skipped without stopping the whole file.
    path = folder / f"{name}.csv"
    with open(path, encoding="utf-8-sig", errors="surrogateescape", newline="") as file:
        rows = csv.reader(file, strict=True)  # strict stops on a broken quote
        header = [title.strip().lower() for title in next(rows, [])]
        if len(set(header)) < len(header):
            raise ValueError(f"{name}.csv has a repeated column")
        for column in columns:
            if column.lower() not in header:
                raise ValueError(f"{name}.csv has no {column} column")
        places = [header.index(column.lower()) for column in columns]
        for row in rows:
            if not row:
                continue  # an empty line
            counts[name] += 1
            if len(row) == len(header) and is_utf8("".join(row)):
                yield [row[place].strip() for place in places]


def is_utf8(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def real_date(text: str, as_of: date) -> date | None:
    """Return the calendar date as written, or None if it is impossible or in the future."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}([T ].*)?", text, re.DOTALL):
        return None
    try:
        day = date.fromisoformat(text[:10])
    except ValueError:
        return None
    return day if day.year >= 1900 and day <= as_of else None


def event_date(text: str, birth: date | None, as_of: date) -> date | None:
    """Return the date of a diagnosis, prescription or test, or None if it can't be right."""
    day = real_date(text, as_of)
    if day and birth and day < birth:
        return None
    return day


def hba1c_percent(value: str, unit: str) -> Decimal | None:
    """Return an HbA1c in %, or None if the number, the unit or the size of it is wrong."""
    if not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", value):
        return None
    number = Decimal(value)
    if unit == "%" and 2 <= number <= 20:
        return number
    if unit.lower() == "mmol/mol" and 10 <= number <= 195:
        percent = number * Decimal("0.09148") + Decimal("2.152")
        return percent.quantize(Decimal("0.1"), ROUND_HALF_UP)
    return None


def age_on(day: date, birth: date) -> int:
    had_birthday = (day.month, day.day) >= (birth.month, birth.day)
    return day.year - birth.year - (0 if had_birthday else 1)


def check(folder: Path, as_of: date) -> tuple[int, dict[str, int]]:
    """Return the number of patients and the number of data lines in each file."""
    counts = {}

    births = {}  # every known patient, with None for a birth date we can't use
    for patient, birth in read(folder, "patients", ["Id", "BIRTHDATE"], counts):
        if patient and patient.lower() not in births:
            births[patient.lower()] = real_date(birth, as_of)

    diabetic = set()
    for patient, code, start in read(folder, "conditions", ["PATIENT", "CODE", "START"], counts):
        patient = patient.lower()
        if patient in births and code == DIABETES:
            # A blank date still counts, because the question takes a diagnosis from any date.
            if not start or event_date(start, births[patient], as_of):
                diabetic.add(patient)

    first_start = {}
    columns = ["PATIENT", "CODE", "DESCRIPTION", "START"]
    for patient, code, drug, start in read(folder, "medications", columns, counts):
        patient = patient.lower()
        if patient not in births or not re.fullmatch(r"[0-9]{1,8}", code):
            continue
        words = " ".join(re.findall("[a-z0-9]+", drug.lower()))  # also removes double spaces
        if METFORMIN.search(words):
            day = event_date(start, births[patient], as_of)
            if day and day < first_start.get(patient, date.max):
                first_start[patient] = day

    high_later = set()
    columns = ["PATIENT", "CODE", "DATE", "TYPE", "VALUE", "UNITS"]
    for patient, code, when, kind, value, unit in read(folder, "observations", columns, counts):
        patient = patient.lower()
        if code != HBA1C or kind != "numeric" or patient not in first_start:
            continue
        day = event_date(when, births[patient], as_of)
        percent = hba1c_percent(value, unit)
        if day and day > first_start[patient] and percent and percent > Decimal("5.7"):
            high_later.add(patient)

    adults = {patient for patient, day in first_start.items()
              if births[patient] and age_on(day, births[patient]) >= 18}
    return len(adults & diabetic & high_later), counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Answer the research question a second way.")
    parser.add_argument("--data", type=Path, required=True, help="folder with the four raw files")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today(), metavar="DATE",
                        help="dates later than this count as the future, default today")
    args = parser.parse_args()
    try:
        answer, counts = check(args.data, args.as_of)
    except (OSError, ValueError, csv.Error) as error:
        sys.exit(f"Stopped. {error}")
    for name, count in counts.items():
        print(f"{name:<13}{count:>10,} rows")
    print("Answer       " + (f"{answer} patients" if answer >= 10 else "under 10"))


if __name__ == "__main__":
    main()
