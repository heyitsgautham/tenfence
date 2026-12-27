"""The cleaning rules, plan sections 5.2 to 5.7."""

from decimal import Decimal

import duckdb
import pytest
from conftest import AS_OF
from test_load import PATIENT, write_raw

from tenfence import clean as cleaning
from tenfence.clean import RULES, check_number, clean, generic_names, read_drugs, read_units
from tenfence.load import FileCount, load
from tenfence.report import balance
from tenfence.settings import Settings, Stop

CONDITION = {"START": "2015-03-10", "PATIENT": "p1", "ENCOUNTER": "e1", "CODE": "44054006"}
DRUG = {"START": "2015-03-10", "PATIENT": "p1", "PAYER": "y1", "CODE": "860975",
        "DESCRIPTION": "24 HR Metformin hydrochloride 500 MG"}
RESULT = {"DATE": "2015-06-01T10:00:00Z", "PATIENT": "p1", "CODE": "4548-4", "VALUE": "6.5",
          "UNITS": "%", "TYPE": "numeric"}
TEXT = RESULT | {"CODE": "72166-2", "VALUE": "Never smoker", "UNITS": "", "TYPE": "text"}


def cleaned(folder, min_count=1, **rows):
    """Load and clean a small folder that holds one good patient unless rows says otherwise."""
    con = duckdb.connect()
    counts = load(con, write_raw(folder, **({"patients": [PATIENT]} | rows)))
    clean(con, Settings(min_count, 15, 40), AS_OF)
    return con, counts


# For each file, a good row and the change that makes each rule fire.
CASES = {
    "patients": (PATIENT | {"Id": "p2"}, {
        "patient_id_missing": {"Id": " "},
        "patient_id_reused": {"Id": "P1", "LAST": "Other"},
        "birth_date_unusable": {"BIRTHDATE": "2027-01-01"},
        "death_date_unusable": {"DEATHDATE": "1979-01-01"},
    }),
    "conditions": (CONDITION, {
        "unknown_patient": {"PATIENT": "p9"},
        "code_invalid": {"CODE": "44054"},
        "date_impossible": {"START": "2015-02-30"},
        "date_in_future": {"START": "2026-12-28"},
        "date_before_birth": {"START": "1980-04-30"},
        "start_missing": {"START": ""},
        "stop_unusable": {"STOP": "2015-03-09"},
    }),
    "medications": (DRUG, {
        "unknown_patient": {"PATIENT": ""},
        "code_invalid": {"CODE": "860975123"},
        "date_missing": {"START": ""},
        "date_impossible": {"START": "10/03/2015"},
        "date_in_future": {"START": "2026-12-28T00:00:00Z"},
        "date_before_birth": {"START": "1980-04-30"},
        "stop_unusable": {"STOP": "soon"},
    }),
    "observations": (RESULT, {
        "unknown_patient": {"PATIENT": "p9"},
        "code_invalid": {"CODE": "Ann Smith"},
        "date_missing": {"DATE": ""},
        "date_impossible": {"DATE": "1899-12-31"},
        "date_in_future": {"DATE": "2026-12-28"},
        "date_before_birth": {"DATE": "1980-04-30"},
        "type_unknown": {"TYPE": "picture"},
        "value_missing": {"VALUE": "NULL"},
        "value_not_a_number": {"VALUE": "<5"},
        "unit_missing": {"UNITS": ""},
        "unit_unknown": {"UNITS": "mg/dL"},
        "value_out_of_range": {"VALUE": "48"},
        "unit_label_fixed": {"CODE": "2885-2", "VALUE": "70", "UNITS": "g/dL"},
        "unit_converted": {"VALUE": "48", "UNITS": "mmol/mol"},
        "text_withheld": TEXT | {"VALUE": "Ann Smith"},
    }),
}


@pytest.mark.parametrize("file, rule, change", [
    (file, rule, change) for file, (_, changes) in CASES.items() for rule, change in changes.items()])
def test_each_rule_touches_its_row_and_no_other(file, rule, change, tmp_path):
    good, _ = CASES[file]
    first = [PATIENT] if file == "patients" else []
    other = {"Id": "p3"} if file == "patients" else {}
    rows = {file: [*first, good, good | other | change]}
    con, counts = cleaned(tmp_path, min_count=2 if rule == "text_withheld" else 1, **rows)
    expected = {entry.name: entry for entry in RULES[file]}[rule]
    assert con.execute("SELECT * FROM row_log").fetchall() == [
        (file, len(rows[file]), "row", expected.action, rule, expected.column, None)]
    assert balance(con, counts)[file].kept == len(rows[file]) - (expected.action == "rejected")


def test_every_rule_has_a_case():
    for file, rules in RULES.items():
        assert {rule.name for rule in rules} == {"repeated_row", *CASES[file][1]}


def test_a_repeated_row_names_the_row_we_kept(tmp_path):
    other = RESULT | {"VALUE": "6.6"}
    con, counts = cleaned(tmp_path, observations=[
        RESULT, other, RESULT | {"VALUE": " 6.5 ", "PATIENT": "P1"}, RESULT])
    log = con.execute("SELECT position, action, rule, kept_position FROM row_log ORDER BY 1").fetchall()
    assert log == [(3, "removed", "repeated_row", 1), (4, "removed", "repeated_row", 1)]
    # The two rows that stay share a time and a lab but not a value.
    assert con.execute("SELECT rows FROM counted_only WHERE item = 'same_time_different_value'"
                       ).fetchone() == (1,)


def test_only_the_first_rule_that_ends_a_row_is_logged(tmp_path):
    con, _ = cleaned(tmp_path, medications=[
        DRUG | {"PATIENT": "p9", "CODE": "x", "START": "bad", "STOP": "bad"}])
    assert con.execute("SELECT rule FROM row_log").fetchall() == [("unknown_patient",)]


@pytest.mark.parametrize("written, day", [
    ("2015-03-10", "2015-03-10"),
    ("2015-03-10T23:30:00Z", "2015-03-10"),
    ("2015-03-10 00:10:00+05:30", "2015-03-10"),
    ("2016-02-29", "2016-02-29"),
    ("2015-02-29", None),
    ("2015-03-10x", None),
    ("2015-3-10", None),
    ("10-03-2015", None),
])
def test_dates_stay_as_written(written, day, tmp_path):
    con, _ = cleaned(tmp_path, conditions=[CONDITION | {"START": written}])
    kept = con.execute("SELECT CAST(day AS TEXT) FROM clean_conditions").fetchall()
    assert kept == ([(day,)] if day else [])


@pytest.mark.parametrize("code, label, text, expected", [
    ("4548-4", "%", "5.70", (None, 5.7, "%")),
    ("4548-4", "MMOL/MOL", "48", ("unit_converted", 6.5, "%")),
    ("4548-4", "mmol/mol", "39", ("unit_converted", 5.7, "%")),
    ("4548-4", "%", "20", (None, 20, "%")),
    ("4548-4", "%", "20.01", ("value_out_of_range", None, None)),
    ("2885-2", "g/dL", "72.5", ("unit_label_fixed", 7.25, "g/dL")),
    ("2885-2", "g/dL", "17", ("value_out_of_range", None, None)),
    ("10834-0", "g/L", "2.5", ("unit_label_fixed", 2.5, "g/dL")),
    ("1742-6", "[iU]/L", "30", ("unit_respelled", 30, "U/L")),
    ("33914-3", "mL/min", "90", ("unit_respelled", 90, "mL/min/{1.73_m2}")),
    ("2160-0", "umol/L", "88.42", ("unit_converted", 1, "mg/dL")),
    ("99999-9", "x", "5", ("unit_not_checked", 5, None)),
    ("4548-4", "%", "1,200", ("value_not_a_number", None, None)),
    ("4548-4", "%", "nan", ("value_not_a_number", None, None)),
    ("4548-4", "%", "6e0", ("value_not_a_number", None, None)),
    ("4548-4", "%", "9" * 400, ("value_not_a_number", None, None)),
])
def test_units(code, label, text, expected):
    assert check_number(read_units(), code, label, text) == expected


def test_rounding_goes_half_up_on_decimals():
    # In floats 0.15 * 0.1 rounds to 0.01.
    assert read_units()["2885-2"]["g/l"].standard(Decimal("0.15")) == 0.02


def test_a_text_row_never_takes_the_number_of_a_numeric_row(tmp_path):
    con, _ = cleaned(tmp_path, observations=[RESULT, RESULT | {"TYPE": "text"}])
    assert con.execute("SELECT number, text_value FROM clean_observations ORDER BY ALL").fetchall() == [
        (6.5, None), (None, "6.5")]


@pytest.mark.parametrize("change", [
    {"factor": ""}, {"fix_label": "maybe"}, {"decimals": "x"}, {"label": "%"}, {"unit": "g"}])
def test_a_wrong_line_in_units_csv_stops_with_its_number(change, monkeypatch):
    good = {"code": "1-1", "name": "a", "label": "%", "unit": "%", "factor": "1", "offset": "0",
            "decimals": "1", "low": "", "high": "", "fix_label": "no"}
    monkeypatch.setattr(cleaning, "rule_rows", lambda name: [good, good | {"label": "x"} | change])
    with pytest.raises(Stop, match="line 3"):
        read_units()


@pytest.mark.parametrize("description, expected", [
    ("24 HR Metformin hydrochloride 500 MG", ["metformin"]),
    ("Glipizide 2.5 MG / metFORMIN 250 MG", ["glipizide", "metformin"]),
    ("Yaz 28 Day Pack", ["drospirenone", "ethinyl estradiol"]),
    ("insulin human  isophane 70 UNT/ML [Humulin]", ["insulin human"]),
    ("Metforminol", []),
    ("Ann Smith", []),
])
def test_drug_names_come_from_the_list(description, expected):
    assert generic_names(read_drugs(), description) == expected


def test_a_drug_we_do_not_know_is_counted_by_its_code(tmp_path):
    con, _ = cleaned(tmp_path, medications=[DRUG | {"DESCRIPTION": "Ann Smith", "CODE": "123"},
                                            DRUG | {"DESCRIPTION": "", "CODE": "45"}])
    assert con.execute("SELECT rows, codes FROM counted_only WHERE item = 'drug_not_listed'"
                       ).fetchone() == (2, ["123", "45"])


def test_a_row_that_vanishes_stops_the_run(tmp_path):
    con, counts = cleaned(tmp_path, conditions=[CONDITION, CONDITION | {"CODE": "x"}])
    counts["conditions"] = FileCount(3, [], 0)
    with pytest.raises(Stop, match="conditions.csv don't add up"):
        balance(con, counts)
