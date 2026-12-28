"""The cleaning rules, on small folders with one odd row each."""

from decimal import Decimal

import duckdb
import pytest
from conftest import AS_OF
from test_load import PATIENT, write_raw

from tenfence import clean as cleaning
from tenfence.clean import COUNTED_ONLY, RULES, check_number, clean, generic_names, read_drugs, read_units
from tenfence.load import FileCount, load
from tenfence.report import balance
from tenfence.settings import Stop, rule_rows

CONDITION = {"START": "2015-03-10", "PATIENT": "p1", "ENCOUNTER": "e1", "CODE": "44054006"}
DRUG = {"START": "2015-03-10", "PATIENT": "p1", "PAYER": "y1", "CODE": "860975",
        "DESCRIPTION": "24 HR Metformin hydrochloride 500 MG"}
RESULT = {"DATE": "2015-06-01T10:00:00Z", "PATIENT": "p1", "CODE": "4548-4", "VALUE": "6.5",
          "UNITS": "%", "TYPE": "numeric"}
TEXT = RESULT | {"CODE": "72166-2", "VALUE": "Never smoker", "UNITS": "", "TYPE": "text"}


def cleaned(folder, **rows):
    """Load and clean a small folder that holds one good patient unless rows says otherwise."""
    con = duckdb.connect()
    counts = load(con, write_raw(folder, **({"patients": [PATIENT]} | rows)))
    clean(con, AS_OF)
    return con, counts


# For each file, a good row and the change that makes each rule fire.
CASES = {
    "patients": (PATIENT | {"Id": "p2"}, {
        "patient_id_missing": {"Id": " "},
        "patient_id_reused": {"Id": "p1", "LAST": "Other"},
        "birth_date_unusable": {"BIRTHDATE": "2027-01-01"},
        "death_date_unusable": {"DEATHDATE": "2026-12-28"},
        "sex_unknown": {"GENDER": "unknown"},
        "race_unknown": {"RACE": "Ann Smith"},
        "ethnicity_unknown": {"ETHNICITY": "Ann Smith"},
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
        "code_invalid": {"CODE": "99000001"},
        "date_missing": {"START": ""},
        "date_impossible": {"START": "10/03/2015"},
        "date_in_future": {"START": "2026-12-28T00:00:00Z"},
        "date_before_birth": {"START": "1980-04-30"},
        "stop_unusable": {"STOP": "2026-12-28"},
        "drug_not_listed": {"DESCRIPTION": "Ann Smith", "CODE": "123"},
        "drug_name_and_code_clash": {"DESCRIPTION": "Lisinopril 10 MG"},
        "drug_left_out": {"DESCRIPTION": "Glipizide 2.5 MG", "CODE": "861731"},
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
        "unit_missing": {"UNITS": "", "CODE": "2345-7"},
        "unit_assumed": {"UNITS": ""},
        "unit_unknown": {"UNITS": "mg/dL"},
        "value_out_of_range": {"VALUE": "48"},
        "unit_label_fixed": {"CODE": "2885-2", "VALUE": "70", "UNITS": "g/dL"},
        "unit_converted": {"VALUE": "48", "UNITS": "mmol/mol"},
        "text_withheld": TEXT | {"VALUE": "Ann Smith"},
        "age_in_scores": {"CODE": "QALY", "VALUE": "70.2", "UNITS": "a"},
        "type_fixed": {"TYPE": "Text"},
        "unit_not_checked": {"CODE": "99999-9"},
    }),
}


@pytest.mark.parametrize("file, rule, change", [
    (file, rule, change) for file, (_, changes) in CASES.items() for rule, change in changes.items()])
def test_each_rule_touches_its_row_and_no_other(file, rule, change, tmp_path):
    good, _ = CASES[file]
    first = [PATIENT] if file == "patients" else []
    other = {"Id": "p3"} if file == "patients" else {}
    rows = {file: [*first, good, good | other | change]}
    con, counts = cleaned(tmp_path, **rows)
    expected = {entry.name: entry for entry in RULES[file]}[rule]
    assert con.execute("SELECT * FROM row_log").fetchall() == [
        (file, len(rows[file]), "row", expected.action, rule, expected.column, None)]
    assert balance(con, counts)[file].kept == len(rows[file]) - (expected.action == "rejected")


@pytest.mark.parametrize("file, good, change", [
    ("patients", PATIENT, {"BIRTHDATE": str(AS_OF), "DEATHDATE": str(AS_OF)}),
    ("patients", PATIENT, {"DEATHDATE": "1980-05-01"}),
    ("patients", PATIENT, {"GENDER": "f", "RACE": "White", "ETHNICITY": "Hispanic"}),
    ("conditions", CONDITION, {"START": str(AS_OF), "STOP": str(AS_OF)}),
    ("conditions", CONDITION, {"START": "1980-05-01"}),
    ("medications", DRUG, {"START": str(AS_OF), "STOP": str(AS_OF)}),
    ("observations", RESULT, {"DATE": f"{AS_OF}T23:59:59Z"}),
    ("observations", RESULT, {"TYPE": "Numeric"}),
])
def test_the_last_good_value_touches_no_rule(file, good, change, tmp_path):
    con, _ = cleaned(tmp_path, **{file: [good | change]})
    assert con.execute("SELECT rule FROM row_log").fetchall() == []


@pytest.mark.parametrize("word", ["NULL", " null "])
def test_the_word_null_in_a_date_is_a_missing_date(word, tmp_path):
    con, _ = cleaned(tmp_path, patients=[PATIENT | {"DEATHDATE": word}],
                     conditions=[CONDITION | {"START": word, "STOP": word}],
                     medications=[DRUG | {"START": word}, DRUG | {"STOP": word}],
                     observations=[RESULT | {"DATE": word}])
    assert con.execute("SELECT file, position, rule FROM row_log ORDER BY ALL").fetchall() == [
        ("conditions", 1, "start_missing"), ("medications", 1, "date_missing"),
        ("observations", 1, "date_missing")]


def test_every_rule_has_a_case():
    for file, rules in RULES.items():
        assert {rule.name for rule in rules} == {"repeated_row", *CASES[file][1]}


def test_a_repeated_row_names_the_row_we_kept(tmp_path):
    other = RESULT | {"VALUE": "6.6"}
    first = RESULT | {"ENCOUNTER": "e1"}
    con, counts = cleaned(tmp_path, observations=[first, other, first | {"VALUE": " 6.5 "}, first])
    log = con.execute("SELECT position, action, rule, kept_position FROM row_log ORDER BY 1").fetchall()
    assert log == [(3, "removed", "repeated_row", 1), (4, "removed", "repeated_row", 1)]


def test_only_the_capitals_of_a_uuid_do_not_matter(tmp_path):
    uuid = "0a1b2c3d-0000-4000-8000-00000000000f"
    people = [PATIENT | {"Id": name} for name in ("local-21", "LOCAL-21", uuid, uuid.upper())]
    condition = CONDITION | {"PATIENT": uuid, "ENCOUNTER": uuid}
    drug = DRUG | {"PATIENT": "LOCAL-21", "PAYER": uuid}
    con, _ = cleaned(tmp_path, patients=people,
                     conditions=[condition, condition | {"PATIENT": uuid.upper(), "ENCOUNTER": uuid.upper()},
                                 condition | {"PATIENT": "local-21"}, condition | {"PATIENT": "Local-21"}],
                     medications=[drug, drug | {"PAYER": uuid.upper()}, drug | {"PAYER": "y1"},
                                  drug | {"PAYER": "Y1"}])
    assert con.execute("SELECT patient FROM clean_patients ORDER BY ALL").fetchall() == [
        (uuid,), ("LOCAL-21",), ("local-21",)]
    assert con.execute("SELECT file, position, rule FROM row_log ORDER BY ALL").fetchall() == [
        ("conditions", 2, "repeated_row"), ("conditions", 4, "unknown_patient"),
        ("medications", 2, "repeated_row"), ("patients", 4, "repeated_row")]


def test_only_the_first_rule_that_ends_a_row_is_logged(tmp_path):
    con, _ = cleaned(tmp_path, medications=[
        DRUG | {"PATIENT": "p9", "CODE": "x", "START": "bad", "STOP": "bad"}])
    assert con.execute("SELECT rule FROM row_log").fetchall() == [("unknown_patient",)]


@pytest.mark.parametrize("written, day", [
    ("2015-03-10", "2015-03-10"),
    ("2015-03-10T23:30:00Z", "2015-03-10"),
    ("2015-03-10 00:10:00+05:30", "2015-03-10"),
    ("2015-03-10T00:10:00.123Z", "2015-03-10"),
    ("2015-03-10 23:59", "2015-03-10"),
    ("2015-03-10T25:99:00Z", None),
    ("2015-03-10T24:00:00Z", None),
    ("2015-03-10T10:00:00+0530", None),
    ("2015-03-10 Ann Smith", None),
    ("2015-03-10T10:00:00Z Ann Smith", None),
    ("2015-03-10T", None),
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
    ("4548-4", "%", "20.0000000000000001", (None, 20, "%")),
    ("4548-4", "%", "20.01", ("value_out_of_range", None, None)),
    ("2885-2", "g/dL", "72.5", ("unit_label_fixed", 7.25, "g/dL")),
    ("2885-2", "g/dL", "17", ("value_out_of_range", None, None)),
    ("8310-5", "Cel", "98.6", ("value_out_of_range", None, None)),
    ("8310-5", "[degF]", "98.6", ("unit_converted", 37, "Cel")),
    ("718-7", "g/dL", "140", ("value_out_of_range", None, None)),
    ("8302-2", "in", "70", ("unit_converted", 177.8, "cm")),
    ("29463-7", "LB", "150", ("unit_converted", 68, "kg")),
    ("2823-3", "mEq/L", "4.1", ("unit_respelled", 4.1, "mmol/L")),
    ("2571-8", "mmol/L", "2", ("unit_converted", 177.1, "mg/dL")),
    ("38483-4", "mg/dL", "89.2", (None, 89.2, "mg/dL")),
    ("4548-4", "%", "+6.", (None, 6, "%")),
    ("4548-4", "%", "00000006.5", (None, 6.5, "%")),
    ("10834-0", "g/L", "2.5", ("unit_label_fixed", 2.5, "g/dL")),
    ("1742-6", "[iU]/L", "30", ("unit_respelled", 30, "U/L")),
    ("33914-3", "mL/min", "90", ("unit_respelled", 90, "mL/min/{1.73_m2}")),
    ("2160-0", "umol/L", "88.42", ("unit_converted", 1, "mg/dL")),
    ("4548-4", None, "6.5", ("unit_assumed", 6.5, "%")),
    ("4548-4", None, "48", ("value_out_of_range", None, None)),
    ("2345-7", None, "90", ("unit_missing", None, None)),
    ("99999-9", "x", "5", ("unit_not_checked", None, None)),
    ("99999-9", None, "5", ("unit_missing", None, None)),
    ("32207-3", "fL", "1234567", ("value_out_of_range", None, None)),
    ("32207-3", "fL", "99000001", ("value_not_a_number", None, None)),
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


def test_ranges_agree_in_every_unit_and_name_a_source():
    for row in rule_rows("units.csv"):
        # A lab with no range would let a 7-digit ID through as its value.
        assert row["low"] and float(row["high"]) < 1_000_000 and row["range_source"]
    for code, labels in read_units().items():
        # A range that is tighter in one unit would reject a patient only because of the unit.
        # Protein and globulin differ on purpose, so that a value never fits both labels.
        limits = [(unit.standard(unit.low), unit.standard(unit.high)) for unit in labels.values()
                  if unit.low is not None and not unit.fix_label and code != "4548-4"]
        for low, high in limits:
            assert low == pytest.approx(limits[0][0], abs=0.1)
            assert high == pytest.approx(limits[0][1], rel=0.01)


def test_a_known_lab_is_a_number_whatever_its_type_says(tmp_path):
    con, _ = cleaned(tmp_path, observations=[RESULT | {"TYPE": "text"}, RESULT | {"TYPE": "", "VALUE": "7"},
                                             RESULT | {"TYPE": "text", "VALUE": "Ann Smith"}])
    assert con.execute("SELECT number, text_value FROM clean_observations").fetchall() == [(6.5, None)]
    assert con.execute("SELECT position, rule FROM row_log ORDER BY ALL").fetchall() == [
        (1, "type_fixed"), (2, "type_unknown"), (3, "value_not_a_number")]


def test_the_reason_for_an_impossible_date_names_the_year_1900():
    rules = [rule for file in RULES.values() for rule in file if rule.name == "date_impossible"]
    assert len(rules) == 3 and all("before 1900" in rule.why for rule in rules)


def test_only_listed_texts_stay_however_many_share_them(tmp_path):
    people = [PATIENT | {"Id": f"p{number}"} for number in range(12)]
    names = [TEXT | {"PATIENT": person["Id"], "VALUE": "Ann Smith"} for person in people]
    con, _ = cleaned(tmp_path, patients=people, observations=[TEXT | {"VALUE": "NEVER smoker"}, *names,
                                                              TEXT | {"CODE": "5767-9"}])
    kept = con.execute("SELECT text_value, count(*) FROM clean_observations GROUP BY ALL ORDER BY ALL")
    assert kept.fetchall() == [("Never smoker", 1), (None, 13)]  # listed, but for another lab


@pytest.mark.parametrize("number", ["999112222", "99000001", "7654321", "1234567", "654321"])
def test_an_id_number_never_gets_through_as_a_code_or_a_value(number, tmp_path):
    person = PATIENT | {"Id": "1234567", "SSN": "999-11-2222", "DRIVERS": "S99000001", "PASSPORT": "X7654321X"}
    con, _ = cleaned(tmp_path, patients=[person, person | {"Id": "p-654321"}],
                     conditions=[CONDITION | {"PATIENT": "1234567", "CODE": number}],
                     medications=[DRUG | {"PATIENT": "1234567", "CODE": number}],
                     observations=[RESULT | {"PATIENT": "1234567"} | change for change in (
                         {"CODE": number}, {"CODE": f"{number[:-1]}-{number[-1]}"},
                         {"VALUE": number, "CODE": "99999-9"},
                         {"VALUE": number, "CODE": "32207-3", "UNITS": "fL"})])
    for file in ("conditions", "medications", "observations"):
        kept = con.execute(f"SELECT * EXCLUDE (patient) FROM clean_{file}").fetchall()
        assert number not in str(kept).replace("-", "")


def test_a_shipped_code_stays_even_when_somebody_has_that_id(tmp_path):
    con, _ = cleaned(tmp_path, patients=[PATIENT, PATIENT | {"Id": "860975"}, PATIENT | {"Id": "44054006"}],
                     conditions=[CONDITION], medications=[DRUG])
    assert con.execute("SELECT rule FROM row_log").fetchall() == []


def test_a_short_id_number_is_only_a_problem_on_its_own_patients_row(tmp_path):
    people = [PATIENT | {"Id": number} for number in ("5640", "5641")]
    drugs = [DRUG | {"PATIENT": "5640", "CODE": code} for code in ("5640", "5641")]
    con, _ = cleaned(tmp_path, patients=people, medications=drugs)
    assert con.execute("SELECT position, rule FROM row_log").fetchall() == [(1, "code_invalid")]


def test_a_value_nobody_can_ask_about_is_withheld(tmp_path):
    con, _ = cleaned(tmp_path, observations=[RESULT | {"CODE": "99999-9"}])
    assert con.execute("SELECT number, unit, text_value FROM clean_observations").fetchall() == [
        (None, None, None)]
    assert con.execute('SELECT action, rule, "column" FROM row_log').fetchall() == [
        ("withheld", "unit_not_checked", "VALUE")]


def test_the_two_scores_that_add_up_to_an_age_lose_their_values(tmp_path):
    con, counts = cleaned(tmp_path, observations=[RESULT | {"CODE": code, "VALUE": value, "UNITS": unit}
        for code, value, unit in (("QALY", "70.2", "a"), ("DALY", "24.1", "a"), ("QOLS", "0.8", "{score}"))])
    assert con.execute("SELECT code, number FROM clean_observations ORDER BY code").fetchall() == [
        ("DALY", None), ("QALY", None), ("QOLS", 0.8)]
    assert balance(con, counts)["observations"].kept == 3


def test_counted_only_items_count_the_right_rows(tmp_path):
    dead = PATIENT | {"DEATHDATE": "2015-06-01"}
    after = {"DATE": "2015-06-02", "ENCOUNTER": "e1"}
    urine = TEXT | {"CODE": "5767-9", "ENCOUNTER": "e1"}
    con, _ = cleaned(tmp_path, patients=[dead], medications=[DRUG, DRUG | {"START": "2015-07-01"}],
                     observations=[RESULT, RESULT | after, RESULT | after | {"VALUE": "6.6"},
                                   urine | {"VALUE": "Cloudy urine (finding)"},
                                   urine | {"VALUE": "Foul smelling urine (finding)"}])
    counts = {f"{item} {file}": con.execute(f"SELECT count(*) FROM {rows}").fetchone()[0]
              for item, file, rows, _ in COUNTED_ONLY if file != "patients"}
    assert list(counts.values()) == [1, 2, 1, 1, 0]


@pytest.mark.parametrize("change", [
    {"factor": ""}, {"fix_label": "maybe"}, {"decimals": "x"}, {"label": "%"}, {"unit": "g"}])
def test_a_wrong_line_in_units_csv_stops_with_its_number(change, monkeypatch):
    good = {"code": "1-1", "name": "a", "label": "%", "unit": "%", "factor": "1", "offset": "0",
            "decimals": "1", "low": "", "high": "", "fix_label": "no"}
    monkeypatch.setattr(cleaning, "rule_rows", lambda name: [good, good | {"label": "x"} | change])
    with pytest.raises(Stop, match="line 3"):
        read_units()


@pytest.mark.parametrize("code, description, finding", [
    ("860975", "Metformin 500 MG", None),
    ("860975", "White tablet", None),
    ("1", "Metformin 500 MG", None),
    ("861731", "Glipizide 2.5 MG", "drug_left_out"),
    ("860975", "Actoplus Met", "drug_left_out"),
    ("860975", "Lisinopril 10 MG", "drug_name_and_code_clash"),
    ("314076", "Metformin 500 MG", "drug_name_and_code_clash"),
])
def test_a_name_and_a_code_clash_only_when_they_share_no_drug(code, description, finding):
    assert generic_names(read_drugs(), code, description)[1] == finding


@pytest.mark.parametrize("code, description, expected", [
    ("1", "24 HR Metformin hydrochloride 500 MG", ["metformin"]),
    ("1", "Glipizide 2.5 MG / metFORMIN 250 MG", ["glipizide", "metformin"]),
    ("1", "MetforminHCl 500 MG", ["metformin"]),
    ("1", "Metformin500", ["metformin"]),
    ("1", "Zituvimet 100 MG", ["metformin", "sitagliptin"]),
    ("1", "Actoplus-Met 15 MG / 850 MG", ["metformin", "pioglitazone"]),
    ("1", "Yaz 28 Day Pack", ["drospirenone", "ethinyl estradiol"]),
    ("1", "insulin human  isophane 70 UNT/ML [Humulin]", ["insulin human"]),
    ("860975", None, ["metformin"]),
    ("861731", "Ann Smith", ["glipizide", "metformin"]),
    ("861731", "Glipizide 2.5 MG", ["glipizide", "metformin"]),  # the name leaves one out
    ("1", "Ann Smith 860975 MG", []),  # a code counts only in the code column
    ("1", None, []),
])
def test_drug_names_come_from_the_list(code, description, expected):
    assert generic_names(read_drugs(), code, description)[0] == expected


def test_a_row_that_vanishes_stops_the_run(tmp_path):
    con, counts = cleaned(tmp_path, conditions=[CONDITION, CONDITION | {"CODE": "x"}])
    counts["conditions"] = FileCount(3, [], 0)
    with pytest.raises(Stop, match="conditions.csv don't add up"):
        balance(con, counts)


def test_a_bad_row_that_appears_twice_is_rejected_twice(tmp_path):
    bad = RESULT | {"DATE": "2015-02-30"}
    con, _ = cleaned(tmp_path, observations=[bad, bad, RESULT, RESULT])
    log = con.execute("SELECT position, rule, kept_position FROM row_log ORDER BY position").fetchall()
    assert [(rule, kept) for _, rule, kept in log[:2]] == [("date_impossible", None)] * 2
    assert log[2][1:] == ("repeated_row", log[2][0] - 1)


def test_a_stop_date_before_birth_goes_when_the_start_is_blank(tmp_path):
    con, _ = cleaned(tmp_path, conditions=[CONDITION | {"START": "", "STOP": "1970-01-01"}])
    assert con.execute("SELECT stop_day FROM clean_conditions").fetchall() == [(None,)]


@pytest.mark.parametrize("offset, kept", [("+05:30", 1), ("-14:00", 1), ("+99:99", 0), ("+05:60", 0)])
def test_a_time_zone_must_be_a_real_one(offset, kept, tmp_path):
    con, _ = cleaned(tmp_path, observations=[RESULT | {"DATE": f"2015-06-01T10:00:00{offset}"}])
    assert con.execute("SELECT count(*) FROM clean_observations").fetchone() == (kept,)


def test_a_birth_date_typed_as_a_code_is_rejected(tmp_path):
    typed = PATIENT["BIRTHDATE"][:10].replace("-", "")
    con, _ = cleaned(tmp_path, conditions=[CONDITION | {"CODE": typed}])
    assert con.execute("SELECT rule FROM row_log").fetchall() == [("code_invalid",)]


def test_a_copy_of_a_reused_id_is_rejected_too(tmp_path):
    other = PATIENT | {"LAST": "Other"}
    con, _ = cleaned(tmp_path, patients=[PATIENT, other, other, PATIENT])
    log = con.execute("SELECT rule FROM row_log ORDER BY position").fetchall()
    assert log == [("patient_id_reused",), ("patient_id_reused",), ("repeated_row",)]


def test_percent_written_out_is_a_unit_of_hba1c(tmp_path):
    con, _ = cleaned(tmp_path, observations=[RESULT | {"UNITS": "percent"}])
    assert con.execute("SELECT number, unit FROM clean_observations").fetchall() == [(6.5, "%")]


def test_blank_details_of_a_patient_are_counted(tmp_path):
    con, _ = cleaned(tmp_path, patients=[
        PATIENT | {"GENDER": "", "BIRTHDATE": "", "RACE": "white", "ETHNICITY": "nonhispanic"}])
    counted = {item: con.execute(f"SELECT count(*) FROM {rows}").fetchone()[0]
               for item, file, rows, _ in COUNTED_ONLY if item.endswith("_blank") and file == "patients"}
    assert counted == {"sex_blank": 1, "race_blank": 0, "ethnicity_blank": 0, "birth_blank": 1}
