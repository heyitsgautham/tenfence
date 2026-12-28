"""Checks the store and both text files for raw identifiers.

The text files are not searched for a lone first name, surname or ZIP code.
In the store, every text cell must be a made-up ID, a code, or a word from a shipped list.
So a name, a birth date or any other raw text fails without a search for it.
"""

import re
from pathlib import Path

from tenfence.hide import PREFIXES
from tenfence.question import ETHNICITIES, RACES
from tenfence.settings import CODE_SHAPES, LONG_NUMBER, rule_rows, shipped_codes

UNITS = {row["unit"] for row in rule_rows("units.csv")}
OTHER_LABS = "|".join({row["code"] for row in rule_rows("units.csv") if row["code"].isalpha()})
MADE_UP = {kind: f"{prefix}-[0-9a-f]{{16}}" for kind, prefix in PREFIXES.items()}

# For each column, the pattern or the list that its text must match, or None for dates and numbers.
# A new column can't reach the store until someone adds it here.
ALLOWED = {
    "patients": {
        **{f"{kind}_id": MADE_UP[kind]
           for kind in ("patient", "name", "address", "ssn", "drivers", "passport")},
        "sex": {"F", "M"}, "race": {*RACES, "other"}, "ethnicity": {*ETHNICITIES, "other"},
        "death_date": None,
    },
    "conditions": {
        "patient_id": MADE_UP["patient"], "encounter_id": MADE_UP["encounter"],
        "code": CODE_SHAPES["diagnosis"], "start_date": None, "stop_date": None, "age_at_start": None,
    },
    "medications": {
        "patient_id": MADE_UP["patient"], "encounter_id": MADE_UP["encounter"],
        "code": CODE_SHAPES["drug"],
        "generics": {name for row in rule_rows("drugs.csv") for name in row["generic"].split("|")},
        "start_date": None, "stop_date": None, "age_at_start": None,
    },
    "observations": {
        "patient_id": MADE_UP["patient"], "encounter_id": MADE_UP["encounter"],
        "code": f"{CODE_SHAPES['lab']}|{OTHER_LABS}", "date": None, "age": None, "value": None,
        "unit": UNITS, "text_value": {row["value"] for row in rule_rows("texts.csv")},
    },
    "build_info": {"dataset_id": "[0-9a-f]{64}", "dates_shifted": None, "min_count": None},
}


def scan(con, store_path: Path, text_files: list[Path]) -> list[str]:
    """Return the places that hold a raw identifier, so an empty list is good.

    It reads cells and not the file's bytes, because DuckDB compresses text.
    """
    identifiers = raw_identifiers(con)
    # A code that we ship can equal somebody's number by chance, so only the other codes can leak.
    shipped, numbers = shipped_codes(), id_numbers(con)
    con.execute("ATTACH '{}' AS store (READ_ONLY)".format(str(store_path).replace("'", "''")))
    columns = con.execute("SELECT table_name, column_name, data_type FROM duckdb_columns() "
                          "WHERE database_name = 'store'").fetchall()
    places = []
    for table, column, kind in columns:
        if column not in ALLOWED.get(table, {}):
            places.append(f"{table}.{column}, which is not an allowed column")
        elif kind.startswith("VARCHAR"):
            cell = f"unnest({column})" if kind == "VARCHAR[]" else column
            cells = con.execute(f"SELECT DISTINCT {cell} FROM store.{table}").fetchall()
            if not all(cell is None or fits(cell, ALLOWED[table][column]) for (cell,) in cells):
                places.append(f"{table}.{column}")
            elif column == "code" and any(cell.replace("-", "") in numbers
                                          for (cell,) in cells if cell not in shipped):
                places.append(f"{table}.{column}")
    con.execute("DETACH store")
    return places + [path.name for path in text_files if holds_any(path, identifiers)]


def fits(cell: str, allowed: str | set | None) -> bool:
    if isinstance(allowed, set):
        return cell in allowed
    return allowed is not None and re.fullmatch(allowed, cell) is not None


def id_numbers(con) -> set[str]:
    """Return the digits of every patient's long ID numbers and birth date.

    A short one can equal a code by chance, so clean.py checks those against the row's own patient.
    """
    rows = con.execute(
        "SELECT unnest([Id, SSN, DRIVERS, PASSPORT, left(BIRTHDATE, 10)]) FROM raw_patients").fetchall()
    numbers = {re.sub("[^0-9]", "", text) for (text,) in rows if text}
    return {number for number in numbers if len(number) >= LONG_NUMBER}


def raw_identifiers(con) -> set[str]:
    """Collect identifiers for the text files, from all raw rows and in lower case."""
    found = con.execute("""
        WITH numbers AS (SELECT unnest([SSN, DRIVERS, PASSPORT]) AS number FROM raw_patients)
        SELECT lower(text) FROM (
            SELECT number AS text FROM numbers
            UNION SELECT regexp_replace(number, '[^0-9A-Za-z]', '', 'g') FROM numbers
            UNION SELECT regexp_replace(number, '[^0-9]', '', 'g') FROM numbers
            UNION SELECT unnest([Id, BIRTHDATE, ADDRESS, FIRST || ' ' || LAST, LAST || ', ' || FIRST,
                                 LAT, LON, HEALTHCARE_EXPENSES]) FROM raw_patients
            UNION SELECT unnest([PATIENT, ENCOUNTER]) FROM raw_conditions
            UNION SELECT unnest([PATIENT, ENCOUNTER, PAYER]) FROM raw_medications
            UNION SELECT unnest([PATIENT, ENCOUNTER]) FROM raw_observations)
        -- A short plain number can equal a row position by chance.
        WHERE text IS NOT NULL AND NOT regexp_full_match(text, '[0-9]{1,7}')""").fetchall()
    return {text for (text,) in found}


def holds_any(path: Path, identifiers: set[str]) -> bool:
    """Return whether a text file holds an identifier of 6 characters or more."""
    text = path.read_text("utf-8").lower()
    # Searching a big log for 100,000 identifiers is slow, so first drop the ones with any 6
    # characters in a row that are nowhere in it.
    pieces = {text[start:start + 6] for start in range(len(text) - 5)}
    return any(all(name[start:start + 6] in pieces for start in range(len(name) - 5)) and name in text
               for name in identifiers if len(name) >= 6)
