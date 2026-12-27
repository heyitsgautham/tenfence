"""Reads the four raw files as text and lists the lines that can't be read."""

import csv
import json
from dataclasses import dataclass
from pathlib import Path

import duckdb

from tenfence.settings import Stop

LAYOUT = {
    "patients": """
        Id BIRTHDATE DEATHDATE SSN DRIVERS PASSPORT PREFIX FIRST LAST SUFFIX MAIDEN MARITAL RACE
        ETHNICITY GENDER BIRTHPLACE ADDRESS CITY STATE COUNTY ZIP LAT LON HEALTHCARE_EXPENSES
        HEALTHCARE_COVERAGE""".split(),
    "conditions": "START STOP PATIENT ENCOUNTER CODE DESCRIPTION".split(),
    "medications": """
        START STOP PATIENT PAYER ENCOUNTER CODE DESCRIPTION BASE_COST PAYER_COVERAGE DISPENSES
        TOTALCOST REASONCODE REASONDESCRIPTION""".split(),
    "observations": "DATE PATIENT ENCOUNTER CODE DESCRIPTION VALUE UNITS TYPE".split(),
}
SPACES = " \t\r\n\v\f\u00a0"  # DuckDB's trim() takes only plain spaces unless we list the others


@dataclass(frozen=True)
class FileCount:
    """What was found in one raw file."""

    rows: int  # readable rows only
    unreadable: list[int]  # physical line numbers
    extra_columns: int


def load(con, folder: Path) -> dict[str, FileCount]:
    """Fill raw_patients, raw_conditions, raw_medications and raw_observations, each with "row"."""
    con.execute("SET temp_directory = ''")  # so raw rows never spill to disk
    for file in LAYOUT:
        if not (folder / f"{file}.csv").is_file():
            raise Stop(f"{file}.csv is missing from {folder}.")
    return {file: load_file(con, folder / f"{file}.csv", file) for file in LAYOUT}


def load_file(con, path: Path, file: str) -> FileCount:
    header = read_header(path, LAYOUT[file])
    # Extra columns are read too, because DuckDB finds broken characters only in columns it reads.
    fields = ", ".join(f"{tidy(name)} AS {name}" for name in header)
    types = ", ".join(f"'{name}': 'VARCHAR'" for name in header)
    try:
        con.execute(f"""
            CREATE TABLE text_{file} AS SELECT {fields}
            FROM read_csv($path, auto_detect=false, header=true, delim=',', quote='"', escape='"',
                          columns={{{types}}}, store_rejects=true)""",
            {"path": str(path), "spaces": SPACES})
    except duckdb.InvalidInputException:
        raise Stop(f"{path.name} can't be read as a CSV file. "
                   "Check that every line has the same kind of line ending.")
    # DuckDB keeps the file's order and numbers a table's rows from 0 in rowid.
    con.execute(f"CREATE VIEW raw_{file} AS SELECT rowid + 1 AS row, * FROM text_{file}")
    bad = con.execute("SELECT DISTINCT line_byte_position, error_type = 'UNQUOTED VALUE' "
                      "FROM reject_errors ORDER BY ALL").fetchall()
    # These two tables hold whole raw lines.
    con.execute("DROP TABLE reject_errors; DROP TABLE reject_scans")
    lines = line_numbers(path, [position for position, _ in bad])
    for line, (_, broken_quote) in zip(lines, bad):
        if broken_quote:
            # After a broken quote nobody can tell where the next row starts.
            raise Stop(f"{path.name} has a broken quote on line {line}. Fix that line and try again.")
    rows = con.execute(f"SELECT count(*) FROM raw_{file}").fetchone()[0]
    return FileCount(rows, sorted(set(lines)), len(header) - len(LAYOUT[file]))


def read_header(path: Path, expected: list[str]) -> list[str]:
    """Return the file's columns in order, with our spelling, and extra_1, extra_2 for the rest."""
    # utf-8-sig drops a byte order mark.
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as file:
        found = next(csv.reader(file), None)
    if found is None:
        raise Stop(f"{path.name} is empty. It needs at least the header line.")
    found = [name.strip().lower() for name in found]
    for name in expected:
        if name.lower() not in found:
            raise Stop(f"{path.name} has no column {name}.")
    if len(set(found)) < len(found):
        raise Stop(f"{path.name} has two columns with the same name.")
    spelling = {name.lower(): name for name in expected}
    return [spelling.get(name, f"extra_{number}") for number, name in enumerate(found, start=1)]


def tidy(column: str) -> str:
    """Return SQL that trims a column and turns an empty text into NULL."""
    text = f"nullif(trim({column}, $spaces), '')"
    if column in ("VALUE", "UNITS"):
        text = f"CASE WHEN lower({text}) <> 'null' THEN {text} END"
    return text


def line_numbers(path: Path, positions: list[int]) -> list[int]:
    """Turn sorted byte positions into line numbers.

    DuckDB's own line number counts records, so it is wrong after a quoted line break.
    """
    if not positions:
        return []
    data = path.read_bytes()
    line_end = b"\n" if b"\n" in data else b"\r"
    lines, line, counted = [], 1, 0
    for position in positions:
        start = position - 1  # DuckDB counts bytes from 1
        while data[start:start + 1] in (b"\r", b"\n"):  # it may point at empty lines before the row
            start += 1
        line += data.count(line_end, counted, start)
        counted = start
        lines.append(line)
    return lines


def make_table(con, name: str, columns: dict[str, str], rows: list[tuple]) -> None:
    """Make a table from Python rows.

    The rows travel as one JSON text, because DuckDB takes 13 seconds to convert 40,000 of them
    one value at a time.
    """
    shape = json.dumps([columns])
    con.execute(f"CREATE TABLE {name} AS SELECT item.* FROM "
                f"(SELECT unnest(from_json($rows, '{shape}')) AS item)",
                {"rows": json.dumps([dict(zip(columns, row, strict=True)) for row in rows])})
