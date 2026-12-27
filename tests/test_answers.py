"""The edge people and the second program, plan sections 7.2 and 7.3."""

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

from tenfence.build import build
from tenfence.count import patients
from tenfence.hide import made_up_id, read_key
from tenfence.madeup import EDGE_PEOPLE, random_people, raw_id
from tenfence.question import parse
from tenfence.settings import REPO, rule_rows
from tenfence.store import open_store

COUNTED = {1, 2, 5, 8, 10, 12, 14, 16, 17, 18, 21, 22, 23, 26}


def matching(out, question, settings) -> set[int]:
    """Return the numbers of the edge people whom the store counts."""
    key = read_key(out.parent / "key")
    numbers = {made_up_id(key, "patient", raw_id("aaa", number)): number
               for number in range(1, len(EDGE_PEOPLE) + 1)}
    with open_store(out, settings) as con:
        return {numbers[patient] for patient in patients(con, parse(question, dates_shifted=True))}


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
    assert matching(tmp_path / "out", research_question, settings) == COUNTED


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
        ours = len(patients(con, parse(question, dates_shifted=True)))
    our_rows = {name: balance.read for name, balance in balances.items()}
    return (ours, our_rows), plain_check.check(folder, AS_OF)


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
        "value_out_of_range", "unit_label_fixed", "unit_converted", "text_withheld",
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


def test_both_programs_know_the_same_metformin_names():
    listed = {row["word"] for row in rule_rows("drugs.csv")
              if "metformin" in row["generic"].split("|")}
    assert listed
    pattern = plain_check.METFORMIN.pattern
    assert set(re.search(r"\((.*)\)", pattern)[1].split("|")) == listed


def test_no_code_holds_the_answer():
    # 66 is the answer on the real data, and 65 is the count just above the next cutoff.
    paths = [path for folder in ["tenfence", "check"] for path in (REPO / folder).rglob("*.py")]
    assert paths
    for path in paths:
        with open(path, "rb") as file:
            numbers = {token.string for token in tokenize.tokenize(file.readline)
                       if token.type == tokenize.NUMBER}
        assert not numbers & {"65", "66"}, path.name
