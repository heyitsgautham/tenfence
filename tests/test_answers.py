"""The edge people and the second program."""

import ast
import csv
import os
import re
import subprocess
import sys
import tokenize

import plain_check
import pytest
from conftest import AS_OF
from edge_people import EDGE_PEOPLE

from tenfence.build import build
from tenfence.count import patients
from tenfence.hide import made_up_id, read_key
from tenfence.madeup import (
    DIABETES, HBA1C, METFORMIN, add_condition, add_drug, add_patient, add_result, no_files,
    random_people, raw_id, write,
)
from tenfence.question import parse
from tenfence.settings import REPO, rule_rows
from tenfence.store import open_store

COUNTED = {1, 2, 5, 8, 10, 12, 14, 16, 17, 18, 21, 22, 23, 26}


def matching(out, question, settings, shift=True) -> set[int]:
    """Return the numbers of the edge people whom the store counts."""
    key = read_key(out.parent / "key")
    numbers = {made_up_id(key, "patient", raw_id("aaa", number), shift): number
               for number in range(1, len(EDGE_PEOPLE) + 1)}
    with open_store(out, settings) as con:
        return {numbers[patient] for patient in patients(con, parse(question, shift))}


def test_edge_people_count_as_planned(edge_store, research_question, settings):
    assert matching(edge_store, research_question, settings) == COUNTED


def drop_age(question):
    del question["start"]["min_age"]


def drop_diabetes(question):
    del question["has"][0]


def allow_the_cutoff(question):
    question["has"][1]["at_least"] = question["has"][1].pop("above")


def allow_the_start_day(question):
    question["has"][1]["when"] = "on_or_after"


def allow_any_date(question):
    question["has"][1]["when"] = "any"


@pytest.mark.parametrize("loosen, joining", [
    (drop_age, {3, 4, 25}),
    (drop_diabetes, {6, 7}),
    (allow_the_cutoff, {9, 19}),
    (allow_the_start_day, {11, 15}),
    (allow_any_date, {11, 13, 15, 24}),
])
def test_every_clause_changes_the_answer(loosen, joining, edge_store, research_question, settings):
    loosen(research_question)
    assert matching(edge_store, research_question, settings) == COUNTED | joining


def test_shifting_dates_keeps_the_same_people(
        edge_folder, edge_store, tmp_path, research_question, settings):
    key = tmp_path / "key"
    key.write_bytes((edge_store.parent / "key").read_bytes())
    build(edge_folder, tmp_path / "out", key, AS_OF, False, settings)
    assert matching(tmp_path / "out", research_question, settings, shift=False) == COUNTED


@pytest.mark.parametrize("zone", ["Asia/Kolkata", "UTC", "America/New_York"])
def test_the_time_zone_changes_nothing(zone, edge_folder, tmp_path):
    # A new process, because Python and DuckDB read the time zone when they start.
    code = ("import sys; from pathlib import Path; from tenfence.cli import main; "
            "sys.exit(main(['run', '--data', sys.argv[1], '--as-of', sys.argv[2]]))")
    done = subprocess.run(
        [sys.executable, "-c", code, str(edge_folder), str(AS_OF)],
        cwd=tmp_path, env=os.environ | {"TZ": zone}, capture_output=True, text=True)
    assert "Answer    14 patients" in done.stdout, done.stderr


def both_programs(folder, out, question, settings):
    """Return the answer and the row counts from the pipeline, then from the second program."""
    balances = build(folder, out, out.parent / "key", AS_OF, True, settings)
    with open_store(out, settings) as con:
        ours = patients(con, parse(question, dates_shifted=True))
    our_rows = {name: balance.read for name, balance in balances.items()}
    found, their_rows = plain_check.check(folder, AS_OF)
    key = read_key(out.parent / "key")
    theirs = {made_up_id(key, "patient", patient) for patient in found}
    assert len(ours) != len(theirs) or ours == theirs  # the same people, and not only as many
    return (len(ours), our_rows), (len(theirs), their_rows)


def test_both_programs_agree_on_the_edge_people(edge_folder, tmp_path, research_question, settings):
    ours, theirs = both_programs(edge_folder, tmp_path / "out", research_question, settings)
    assert ours == theirs
    assert theirs[0] == len(COUNTED)


def test_both_programs_agree_on_50_random_folders(tmp_path, research_question, settings):
    answers, rules = set(), set()
    for seed in range(50):
        place = tmp_path / str(seed)
        folder = place / "data"
        folder.mkdir(parents=True)
        random_people(folder, seed, 60)
        ours, theirs = both_programs(folder, place / "out", research_question, settings)
        assert ours == theirs, f"seed {seed}"
        answers.add(theirs[0])
        with open(place / "out" / "row_log.csv", encoding="utf-8", newline="") as file:
            rules |= {row["rule"] for row in csv.DictReader(file)}
    # The folders prove little unless their answers vary and their rows break most of the rules.
    assert len(answers) > 5
    assert rules >= {
        "unreadable_line", "repeated_row", "patient_id_reused", "birth_date_unusable",
        "unknown_patient", "start_missing", "date_missing", "date_impossible", "date_in_future",
        "date_before_birth", "value_missing", "value_not_a_number", "unit_missing", "unit_unknown",
        "value_out_of_range", "unit_label_fixed", "unit_converted", "unit_assumed",
        "text_withheld",
    }


def test_the_second_program_uses_only_the_standard_library():
    tree = ast.parse((REPO / "check" / "plain_check.py").read_text("utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module)
    assert {name.split(".")[0] for name in names} <= sys.stdlib_module_names


def test_both_programs_know_the_same_metformin_names_and_codes():
    listed = {row["word"] for row in rule_rows("drugs.csv")
              if "metformin" in row["generic"].split("|")}
    codes = {word for word in listed if word.isdigit()}
    brands = re.search(r"\((.*)\)", plain_check.BRANDS.pattern)[1].split("|")
    assert codes == plain_check.METFORMIN_CODES
    assert set(brands) == listed - codes - {"metformin"}


# The answers below come from the brief, because two programs that agree can be wrong together.
@pytest.mark.parametrize("answer, changes", [
    (1, [{"TYPE": "Numeric"}, {"TYPE": "text"}, {"VALUE": "+6.5"}, {"VALUE": "6."},
         {"VALUE": "\u20036.5"}, {"VALUE": "00000006.5"}, {"VALUE": "0" * 400 + "6.5"},
         {"VALUE": "5.70000000000001"}, {"VALUE": "20.0000000000000001"},
         {"UNITS": ""}, {"UNITS": "NULL"}, {"UNITS": "mmol/mol", "VALUE": "00000048"},
         {"DATE": "2015-06-01 08:30"}, {"DATE": "2015-06-01T08:30:00.250+05:30"}]),
    (0, [{"VALUE": "5.7000000000000001"}, {"VALUE": "5.7000000000000003"},
         {"UNITS": "", "VALUE": "48"}, {"TYPE": "text", "VALUE": "high"}, {"TYPE": "other"},
         {"VALUE": "1e1"}, {"VALUE": "."}, {"DATE": "2015-06-01T25:99:00Z"},
         {"DATE": "2015-06-01 in the morning"}, {"DATE": "2015-06-01T"},
         {"DATE": "2015-06-01T24:00:00Z"}]),
])
def test_both_programs_read_an_odd_result_right(
        answer, changes, tmp_path, research_question, settings):
    for number, change in enumerate(changes):
        files = one_patient()
        files["observations"][0] |= change
        agree(files, tmp_path / str(number), research_question, settings, answer)


@pytest.mark.parametrize("answer, changes", [
    (1, [{"DESCRIPTION": "MetforminHCl"}, {"DESCRIPTION": "Metformin500"},
         {"DESCRIPTION": "metformin_er"}, {"DESCRIPTION": "Actoplus  Met"},
         {"DESCRIPTION": "Zituvimet"}, {"DESCRIPTION": ""}, {"DESCRIPTION": "White tablet"},
         {"DESCRIPTION": "", "CODE": "861025"}, {"CODE": "1"},
         # The name and the code share a drug, and one of them leaves the other drug out.
         {"DESCRIPTION": "Actoplus Met"}, {"DESCRIPTION": "Glipizide 2.5 MG", "CODE": "861731"}]),
    (0, [{"DESCRIPTION": "", "CODE": "314076"}, {"DESCRIPTION": "Actos", "CODE": "314076"},
         # The name and the code are for two different drugs, so nobody can tell which one is wrong.
         {"DESCRIPTION": "Actos"}, {"CODE": "314076"}]),
])
def test_both_programs_read_an_odd_drug_right(
        answer, changes, tmp_path, research_question, settings):
    for number, change in enumerate(changes):
        files = one_patient()
        files["medications"][0] |= change
        agree(files, tmp_path / str(number), research_question, settings, answer)


def test_a_number_has_at_most_7_digits_before_the_point():
    for text in ["1234567", "0001234567.5", "-.5"]:
        assert plain_check.NUMBER.fullmatch(text)
    for text in ["12345678", "12345678.5", "00012345678"]:
        assert not plain_check.NUMBER.fullmatch(text)


@pytest.mark.parametrize("column, number, code, answer", [
    ("DRIVERS", "S9900001", "9900001", 0),
    ("PASSPORT", "X12X", "12", 0),
    ("SSN", "99-00-001", "9900001", 0),
    ("Id", "local-21", "21", 0),
    ("DRIVERS", "S9900001", "9900002", 1),
    ("DRIVERS", "S861025", "861025", 1),  # a listed code stays a code
])
def test_both_programs_refuse_an_id_number_as_a_drug_code(
        column, number, code, answer, tmp_path, research_question, settings):
    files = one_patient()
    files["patients"][0][column] = number
    if column == "Id":
        for name in ["conditions", "medications", "observations"]:
            files[name][0]["PATIENT"] = number
    files["medications"][0]["CODE"] = code
    agree(files, tmp_path, research_question, settings, answer)


def test_both_programs_keep_a_code_that_equals_the_short_id_of_somebody_else(
        tmp_path, research_question, settings):
    files = one_patient()
    add_patient(files, 2, "1975-01-01")
    files["patients"][-1]["Id"] = "5640"
    files["medications"][0]["CODE"] = "5640"
    agree(files, tmp_path, research_question, settings, answer=1)


def test_both_programs_keep_capitals_apart_unless_the_id_is_a_uuid(
        tmp_path, research_question, settings):
    files = one_patient()
    # Two people whose IDs differ only in capitals. Neither counts, but merged they would.
    for patient, number in [("local-21", 2), ("LOCAL-21", 3)]:
        add_patient(files, number, "1975-01-01")
        files["patients"][-1]["Id"] = patient
        add_condition(files, patient, DIABETES, "2014-01-01")
    add_drug(files, "local-21", METFORMIN, "2015-03-10")
    add_result(files, "LOCAL-21", HBA1C, "2015-06-01", "6.5", "%")
    files["observations"][0]["PATIENT"] = files["observations"][0]["PATIENT"].upper()
    agree(files, tmp_path, research_question, settings, answer=1)


def one_patient():
    """Return the files of one patient who counts."""
    files = no_files()
    patient = add_patient(files, 1, "1975-01-01")
    add_condition(files, patient, DIABETES, "2014-01-01")
    add_drug(files, patient, METFORMIN, "2015-03-10")
    add_result(files, patient, HBA1C, "2015-06-01", "6.5", "%")
    return files


def agree(files, place, question, settings, answer):
    (place / "data").mkdir(parents=True)
    write(place / "data", files)
    ours, theirs = both_programs(place / "data", place / "out", question, settings)
    assert (ours[0], theirs[0]) == (answer, answer), files
    assert ours == theirs


def test_no_code_holds_the_answer():
    # 66 is the answer on the real data, and 65 is the count at the next cutoff.
    paths = [path for folder in ["tenfence", "check"] for path in (REPO / folder).rglob("*.py")]
    assert paths
    for path in paths:
        with open(path, "rb") as file:
            words = {token.string.strip("\"'") for token in tokenize.tokenize(file.readline)}
        assert not words & {"65", "66"}, path.name


def test_both_programs_read_null_as_a_blank_diagnosis_date(tmp_path, research_question, settings):
    files = one_patient()
    files["conditions"][0] |= {"START": "null"}
    agree(files, tmp_path, research_question, settings, 1)
