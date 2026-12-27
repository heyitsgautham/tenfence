"""The 26 people who test the age, diabetes, cutoff and date rules of the research question."""

from pathlib import Path

from tenfence.madeup import (
    COMBINED, DIABETES, HBA1C, METFORMIN, PREDIABETES, add_condition, add_drug, add_patient,
    add_result, no_files, write,
)

# What makes each edge person differ from person 1, who takes metformin at 40 and has a high result after it.
# "starts" are metformin dates, and "tests" are HbA1c results as (date, value, unit).
EDGE_PEOPLE = [
    {},
    {"birth": "1997-03-10"},
    {"birth": "1997-03-11"},
    {"birth": "2000-02-29", "starts": ["2018-02-28"], "tests": [("2018-06-01", "6.5", "%")]},
    {"birth": "2000-02-29", "starts": ["2018-03-01"], "tests": [("2018-06-01", "6.5", "%")]},
    {"condition": None},
    {"condition": PREDIABETES},
    {"diagnosed": "2016-01-01"},
    {"tests": [("2015-06-01", "5.7", "%")]},
    {"tests": [("2015-06-01", "5.8", "%")]},
    {"starts": ["2015-03-10T08:00:00Z"], "tests": [("2015-03-10T09:00:00Z", "6.5", "%")]},
    {"tests": [("2015-03-11T00:30:00Z", "6.5", "%")]},
    {"tests": [("2015-01-05", "6.5", "%")]},
    {"starts": ["2015-03-10T23:30:00Z"], "tests": [("2015-03-11T00:10:00Z", "6.5", "%")]},
    {"starts": ["2015-03-10T10:00:00Z"], "tests": [("2015-03-10T20:00:00Z", "6.5", "%")]},
    {"starts": ["2015-09-01", "2015-03-10"]},
    {"drug": COMBINED},
    {"tests": [("2015-06-01", "48", "mmol/mol")]},
    {"tests": [("2015-06-01", "39", "mmol/mol")]},
    {"tests": [("2015-06-01", "48", "%")]},
    {"capitals": True},
    {"repeat": True},
    {"diagnosed": ""},
    {"starts": ["2015-02-30", "2015-09-01"]},
    {"birth": ""},
    {"death": "2015-05-01"},
]


def edge_people(folder: Path) -> None:
    """Write the raw files of the edge people."""
    files = no_files()
    usual = {"birth": "1975-01-01", "death": "", "condition": DIABETES, "diagnosed": "2014-01-01",
             "drug": METFORMIN, "starts": ["2015-03-10"], "tests": [("2015-06-01", "6.5", "%")],
             "capitals": False, "repeat": False}
    for number, change in enumerate(EDGE_PEOPLE, start=1):
        person = usual | change
        patient = add_patient(files, number, person["birth"], death=person["death"])
        if person["condition"]:
            add_condition(files, patient, person["condition"], person["diagnosed"])
        for start in person["starts"]:
            add_drug(files, patient, person["drug"], start)
        spelled = patient.upper() if person["capitals"] else patient
        for day, value, unit in person["tests"]:
            add_result(files, spelled, HBA1C, day, value, unit)
        if person["repeat"]:
            files["observations"].append(files["observations"][-1])
    write(folder, files)
