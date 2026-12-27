"""Feeds bad inputs to the pipeline and the guard, and records what each one does."""

import csv
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from tenfence.build import build
from tenfence.hide import made_up_id, read_key
from tenfence.ledger import ask
from tenfence.madeup import (
    DIABETES, HBA1C, HEART_DISEASE, PROTEIN, SMOKING, STROKE, Files, add_patient, add_result,
    hero_files, raw_id, write,
)
from tenfence.settings import Settings
from tenfence.store import TABLES, open_store


@dataclass(frozen=True)
class Case:
    """One bad input and its result."""

    bad_input: str
    expected: str
    actual: str
    passed: bool


@dataclass(frozen=True)
class BadRow:
    """One bad row and where it sits in the raw files."""

    bad_input: str
    expected: str
    file: str
    position: str  # such as "row 49" or "line 60", as in row_log.csv
    patient: str = ""  # set when the row belongs to a patient with no other results
    secret: str = ""  # text that no output may hold


def add_bad_rows(files: Files) -> list[BadRow]:
    """Add the bad rows to a tidy folder, each result with a new patient of its own."""
    bad_rows = []

    def result(bad_input, expected, lab, day, value, unit, kind="numeric", patient="", secret=""):
        patient = patient or add_patient(files, 201 + len(bad_rows), "1970-01-01")
        add_result(files, patient, lab, day, value, unit, kind)
        position = f"row {len(files['observations'])}"
        bad_rows.append(BadRow(bad_input, expected, "observations", position, patient, secret))

    june = "2015-06-01"
    result("HbA1c of 48 in mmol/mol", "repaired as unit_converted, stored as 6.5 %",
           HBA1C, june, "48", "mmol/mol")
    result("HbA1c of 48 labelled %", "rejected as value_out_of_range", HBA1C, june, "48", "%")
    result("HbA1c in mg/dL", "rejected as unit_unknown", HBA1C, june, "120", "mg/dL")
    result("Total protein of 70 labelled g/dL", "repaired as unit_label_fixed, stored as 7.0 g/dL",
           PROTEIN, june, "70", "g/dL")
    result("A test on 30 February", "rejected as date_impossible",
           HBA1C, "2015-02-30", "6.5", "%")
    result("A test before the patient was born", "rejected as date_before_birth",
           HBA1C, "1960-06-01", "6.5", "%")
    unknown = raw_id("fff", 1)
    result("A test for an unknown patient", "rejected as unknown_patient, no output holds the ID",
           HBA1C, june, "6.5", "%", patient=unknown, secret=unknown)
    result('The word "high" as a number', "rejected as value_not_a_number",
           HBA1C, june, "high", "%")
    first = files["patients"][0]
    name = f"{first['FIRST']} {first['LAST']}"
    result("A patient's name typed as a text result",
           "withheld as text_withheld, no output holds the name",
           SMOKING, june, name, "", kind="text", secret=name)

    files["patients"].append(first | {"BIRTHDATE": "1950-01-01"})
    bad_rows.append(BadRow("The same patient ID with different details",
                           "rejected as patient_id_reused",
                           "patients", f"row {len(files['patients'])}"))
    return bad_rows


def research_question(cutoff: float, **more) -> dict:
    """Return the research question at another cutoff, with an extra block if needed."""
    return {"start": {"drug": "metformin", "min_age": 18},
            "has": [{"diagnosis": DIABETES[0]},
                    {"lab": HBA1C[0], "above": cutoff, "when": "after"}]} | more


BAD_QUESTIONS = [  # what is bad, the expected replies, the questions in order
    ("A question built to match one person", "refused",
     [{"start": {"drug": "metformin", "min_age": 40, "max_age": 40}, "patient": {"sex": "F"},
       "has": [{"diagnosis": STROKE[0]}, {"diagnosis": HEART_DISEASE[0]}]}]),
    ("Two questions that differ by one person", "answered, refused",
     [research_question(5.7), research_question(5.8)]),
    ("Three questions that add up to one person", "answered, answered, refused",
     [research_question(5.8), research_question(5.7, patient={"sex": "F"}),
      research_question(5.7, patient={"sex": "M"})]),
]


def run_cases(settings: Settings) -> list[Case]:
    """Try every bad input on a made-up folder, and return the results in order."""
    with tempfile.TemporaryDirectory() as temp:
        data, out, key_path = Path(temp) / "data", Path(temp) / "out", Path(temp) / "key"
        data.mkdir()
        files = hero_files()
        bad_rows = add_bad_rows(files)
        write(data, files)
        with open(data / "observations.csv", "a", encoding="utf-8", newline="") as file:
            file.write("2015-06-01,a line that stops early\n")
        line = len(files["observations"]) + 2  # after the header and the rows
        bad_rows.append(BadRow("A line with missing columns", "rejected as unreadable_line",
                               "observations", f"line {line}"))
        build(data, out, key_path, date.today(), True, settings)

        with open_store(out, settings) as con:
            results = [(bad.bad_input, bad.expected, row_result(con, out, read_key(key_path), bad))
                       for bad in bad_rows]
            for number, (bad_input, expected, questions) in enumerate(BAD_QUESTIONS):
                replies = [ask(question, con, f"case-{number}", Path(temp) / "ledger.db", settings)
                           for question in questions]
                results.append((bad_input, expected, ", ".join(reply.status for reply in replies)))
    return [Case(*result, passed=result[1] == result[2]) for result in results]


def row_result(con, out: Path, key: bytes, bad: BadRow) -> str:
    """Say what the row log and the store hold for one bad row."""
    with open(out / "row_log.csv", encoding="utf-8", newline="") as file:
        logged = [f"{row['action']} as {row['rule']}" for row in csv.DictReader(file)
                  if row["file"] == bad.file
                  and f"{row['position_kind']} {row['position']}" == bad.position]
    result = ", ".join(logged) or "not in the row log"
    if bad.patient:
        stored = con.execute(
            "SELECT value, unit FROM observations WHERE patient_id = ? AND value IS NOT NULL",
            [made_up_id(key, "patient", bad.patient)]).fetchall()
        result += "".join(f", stored as {value} {unit}" for value, unit in stored)
    if bad.secret:
        kind = "ID" if bad.secret == bad.patient else "name"
        found = bad.secret.lower() in all_output(con, out).lower()
        result += f", {'AN' if found else 'no'} output holds the {kind}"
    return result


def all_output(con, out: Path) -> str:
    """Return the whole store and both text files as one text, which is short for these people."""
    rows = [str(con.execute(f"SELECT * FROM {table}").fetchall()) for table in TABLES]
    texts = [(out / name).read_text("utf-8") for name in ["report.md", "row_log.csv"]]
    return "\n".join(rows + texts)
