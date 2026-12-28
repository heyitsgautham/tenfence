"""Checking questions, reading them back, and matching patients."""

import json
from datetime import date

import pytest

from tenfence.count import everyone, patients
from tenfence.question import TEXTS, BadQuestion, english, key, parse, read_file
from tenfence.settings import QUESTIONS, Stop

LAB = {"lab": "4548-4"}


def problems(raw, dates_shifted=True):
    with pytest.raises(BadQuestion) as error:
        parse(raw, dates_shifted)
    return error.value.problems


# Reading it back


def test_the_research_question_in_english(research_question):
    assert english(parse(research_question, True)) == (
        "Patients who started metformin at age 18 or over, have type 2 diabetes (44054006) on any "
        "date, and have at least 1 HbA1c result above 5.7 % on a later day than the start.")


@pytest.mark.parametrize("raw, text", [
    ({"patient": {"sex": "F", "race": "black"}}, "are female and of race black"),
    ({"start": {"diagnosis": "44054006", "max_age": 60}},
     "were first diagnosed with type 2 diabetes (44054006) at age 60 or under"),
    ({"start": {"drug": "metformin", "on_or_after": "2015-01-01", "before": "2016-01-01"}},
     "started metformin on or after 2015-01-01 and before 2016-01-01"),
    ({"has": [{"drug": ["metformin", "860975"], "absent": True}]},
     "do not have a prescription for RxNorm code 860975 or metformin on any date"),
    ({"has": [{**LAB, "at_least": 6, "below": 6.25, "min_times": 2, "min_age": 40, "max_age": 50}]},
     "have HbA1c results at or above 6 and below 6.25 % at age 40 to 50 on at least 2 different dates"),
    ({"start": {"lab": "18262-6", "above": 130, "min_age": 40}},
     "had a first LDL cholesterol result above 130 mg/dL at age 40 or over"),
    ({"start": {"lab": "72166-2", "is": "Never smoker"}},
     'had a first smoking status result of "Never smoker"'),
    ({"start": {"drug": ["simvastatin", "atorvastatin"]}}, "started atorvastatin or simvastatin"),
    ({"has": [{"lab": "72166-2", "is": "Never smoker"}]},
     'have at least 1 smoking status result of "Never smoker" on any date'),
    ({"start": {"drug": "metformin"}, "has": [{**LAB, "when": "after", "within_days": 30}]},
     "started metformin and have at least 1 HbA1c result on a later day than the start "
     "and within 30 days of it"),
    ({"has": [{"diagnosis": "99999999"}, {"lab": "1-1"}]},
     "have diagnosis code 99999999 on any date and have at least 1 lab code 1-1 result on any date"),
])
def test_other_questions_in_english(raw, text):
    assert english(parse(raw, False)) == f"Patients who {text}."


def test_every_text_lab_reads_back_by_name():
    for lab, value in TEXTS:
        assert "lab code" not in english(parse({"has": [{"lab": lab, "is": value}]}, True)), lab


# Standard form


def test_the_same_question_written_two_ways_has_one_key():
    short = {"start": {"drug": "metformin"},
             "has": [{"diagnosis": ["44054006", "230690007"]}, {**LAB, "above": 5.70}, {**LAB, "above": 6}]}
    long = {"has": [{"above": 6.0, "lab": ["4548-4"], "when": "any", "min_times": 1, "absent": False},
                    {**LAB, "above": 5.7}, {**LAB, "above": 5.7},
                    {"diagnosis": ["230690007", "44054006", "44054006"]}],
            "start": {"drug": "metformin"}}
    assert key(parse(short, True)) == key(parse(long, True))


@pytest.mark.parametrize("change", [
    {"above": 5.8}, {"when": "before"}, {"within_days": 30}, {"min_age": 1}, {"min_times": 2}, {"absent": True}])
def test_each_field_changes_the_key(change):
    block = {**LAB, "above": 5.7, "when": "after"}
    start = {"drug": "metformin"}
    keys = {key(parse({"start": start, "has": [has]}, True)) for has in (block, {**block, **change})}
    assert len(keys) == 2


def test_a_date_from_toml_and_from_json_are_the_same():
    keys = {key(parse({"start": {"drug": "metformin", "before": day}}, False))
            for day in (date(2015, 1, 2), "2015-01-02")}
    assert len(keys) == 1


# Bad questions


@pytest.mark.parametrize("raw, problem", [
    (None, "A question can hold only"),
    ({"zebra": 1}, "A question can hold only"),
    ({}, "at least one"),
    ({"has": []}, "at least one"),
    ({"patient": {}, "start": {"drug": "metformin"}}, "patient needs at least one"),
    ({"has": {"lab": "4548-4"}}, "has must be a list"),
    ({"has": [LAB] * 9}, "at most 8"),
    ({"has": ["zebra"]}, "has[0] must be a block"),
    ({"has": [{**LAB, "zebra": 1}]}, "has[0] has an unknown field"),
    ({"has": [{"above": 5}]}, "exactly one"),
    ({"has": [{**LAB, "drug": "metformin"}]}, "exactly one"),
    ({"has": [{"lab": []}]}, "1 to 10"),
    ({"has": [{"lab": [f"{n}-1" for n in range(11)]}]}, "1 to 10"),
    ({"has": [{"lab": [["zebra"]]}]}, "has[0].lab must be a lab code"),
    ({"has": [{"diagnosis": 44054006}]}, "in quotes"),
    ({"has": [{"diagnosis": "٤٤٠٥٤٠٠٦"}]}, "6 to 18 digits"),  # digits, but not 0 to 9
    ({"has": [{"drug": "zebra"}]}, "rules/drugs.csv"),
    ({"start": {"drug": ["metformin", "zebra"]}}, "rules/drugs.csv"),
    ({"start": {"drug": []}}, "1 to 10"),
    ({"start": {**LAB, "drug": "metformin"}}, "exactly one"),
    ({"start": {"drug": "metformin", "above": 5}}, "start can compare numbers only for a lab"),
    ({"start": {"lab": "99-9", "above": 5}}, "start.lab has no row in rules/units.csv"),
    ({"start": {**LAB, "is": "Never smoker"}}, "start.is isn't a value"),
    ({"start": {**LAB, "above": 6, "below": 6}}, "leaves no number"),
    ({"start": {"lab": "QALY"}}, "can't be QALY"),
    ({"has": [{"lab": "72166-2", "is": "zebra"}]}, "has[0].is isn't a value of this lab"),
    ({"has": [{"lab": ["72166-2", "4548-4"], "is": "Never smoker"}]}, "has[0].is isn't a value"),
    ({"has": [{"drug": "metformin", "is": "Never smoker"}]}, "has[0].is isn't a value"),
    ({"has": [{"lab": "72166-2", "is": ["Never smoker"]}]}, "must be text"),
    ({"has": [{"diagnosis": "44054006", "above": 5}]}, "only for a lab"),
    ({"has": [LAB, {"lab": "99-9", "above": 5}]}, "has[1].lab has no row in rules/units.csv"),
    ({"has": [{"lab": ["4548-4", "2085-9"], "above": 5}]}, "mixes units"),
    ({"has": [{**LAB, "above": "5.7"}]}, "ordinary number"),
    ({"has": [{**LAB, "above": True}]}, "ordinary number"),
    ({"has": [{**LAB, "above": float("nan")}]}, "ordinary number"),
    ({"has": [{**LAB, "above": float("inf")}]}, "ordinary number"),
    ({"has": [{**LAB, "above": 10**400}]}, "ordinary number"),
    ({"has": [{**LAB, "when": "zebra"}]}, "one of any, before"),
    ({"has": [{**LAB, "when": "after"}]}, "needs a start block"),
    ({"start": {"drug": "metformin"}, "has": [{**LAB, "within_days": 5}]}, "within_days needs"),
    ({"has": [{**LAB, "min_times": 0}]}, "whole number from 1"),
    ({"has": [{**LAB, "min_times": True}]}, "whole number from 1"),
    ({"has": [{**LAB, "absent": 1}]}, "true or false"),
    ({"start": {"drug": "metformin", "min_age": 91}}, "from 0 to 90"),
    ({"start": {"drug": "metformin", "before": "2015-01-01"}}, "--no-shift"),
    ({"start": {"drug": "metformin", "before": "2015-02-30"}}, "real date"),
    ({"start": {"drug": "metformin", "before": "20150101"}}, "real date"),
    ({"patient": {"sex": "zebra"}}, "one of F, M"),
])
def test_a_bad_question_says_what_is_allowed_and_never_repeats_the_input(raw, problem):
    found = " | ".join(problems(raw))
    assert problem in found
    assert "zebra" not in found


@pytest.mark.parametrize("raw", [
    {"start": {"drug": "metformin", "min_age": 41, "max_age": 40}},
    {"has": [{"diagnosis": "44054006", "min_age": 41, "max_age": 40}]},
    {"has": [{"lab": "4548-4", "above": 6, "below": 5}]},
    {"has": [{"lab": "4548-4", "above": 6, "below": 6}]},
    {"has": [{"lab": "4548-4", "at_least": 6, "below": 6}]},
    {"has": [{"lab": "4548-4", "above": 6, "at_most": 6}]},
    {"has": [{"lab": "4548-4", "at_least": 6.1, "at_most": 6}]},
])
def test_limits_that_nothing_can_fit_are_not_a_question(raw):
    with pytest.raises(BadQuestion) as wrong:
        parse(raw, dates_shifted=True)
    assert len(wrong.value.problems) == 1


@pytest.mark.parametrize("change", [{"lab": "QALY"}, {"lab": ["DALY", "4548-4"], "above": 40}])
def test_a_score_that_gives_away_the_age_is_not_a_question(change):
    with pytest.raises(BadQuestion, match="add up to the patient's age"):
        parse({"has": [change]}, dates_shifted=True)


def test_limits_that_meet_are_a_question():
    parse({"start": {"drug": "metformin", "min_age": 40, "max_age": 40},
           "has": [{"lab": "4548-4", "at_least": 6, "at_most": 6}]}, dates_shifted=True)


def test_every_problem_is_listed_once():
    raw = {"start": {"drug": "zebra", "min_age": -1}, "has": [{**LAB, "above": "x"}, {}]}
    assert len(problems(raw)) == 4


def test_a_file_that_is_missing_or_not_toml_stops(tmp_path):
    (tmp_path / "bad.toml").write_text("[start")
    for name in ("bad.toml", "missing.toml"):
        with pytest.raises(Stop):
            read_file(tmp_path / name)


@pytest.mark.parametrize("path", sorted(QUESTIONS.glob("*.toml")), ids=lambda path: path.name)
def test_every_shipped_question_is_valid_and_also_works_as_json(path):
    raw = read_file(path)
    same = json.loads(json.dumps(raw))
    assert key(parse(raw, True)) == key(parse(same, True))


# Matching patients


@pytest.fixture
def store(tiny_store):
    """Four patients, where P-1 is the plain case and the others each bend one thing."""
    tiny_store.execute("""
        INSERT INTO patients (patient_id, sex, race) VALUES
            ('P-1', 'F', 'black'), ('P-2', 'M', 'white'), ('P-3', 'F', NULL), ('P-4', NULL, NULL);
        INSERT INTO conditions (patient_id, code, start_date, age_at_start) VALUES
            ('P-1', '44054006', '2015-01-01', 40), ('P-2', '44054006', NULL, NULL);
        INSERT INTO medications (patient_id, code, generics, start_date, age_at_start) VALUES
            ('P-1', '860975', ['metformin'], '2016-05-01', 41),
            ('P-1', '860975', ['metformin'], '2015-05-01', 40),
            ('P-2', '111', ['glipizide', 'metformin'], '2015-05-01', 17),
            ('P-3', '222', [], '2015-05-01', 90),
            ('P-4', '860975', ['metformin'], '2015-05-01', NULL);
        INSERT INTO observations (patient_id, code, date, age, value) VALUES
            ('P-1', '4548-4', '2015-05-01', 40, 7.0), ('P-1', '4548-4', '2015-05-31', 40, 5.7),
            ('P-1', '4548-4', '2015-05-31', 40, 5.7), ('P-2', '4548-4', '2015-04-30', 16, 9.0),
            ('P-2', '4548-4', '2015-05-02', 17, 5.8), ('P-3', '4548-4', '2015-05-02', 90, NULL);
        INSERT INTO observations (patient_id, code, date, text_value) VALUES
            ('P-3', '72166-2', '2015-05-02', 'Never smoker'), ('P-4', '72166-2', '2015-05-02', 'Former smoker')
    """)
    return tiny_store


METFORMIN = {"drug": "metformin"}


def with_start(**has):
    return {"start": METFORMIN, "has": [{**LAB, **has}]}


@pytest.mark.parametrize("raw, expected", [
    ({"start": METFORMIN}, "124"),
    ({"start": {"drug": "860975"}}, "14"),
    ({"start": {**METFORMIN, "min_age": 18}}, "1"),  # an unknown age never matches
    ({"start": {**METFORMIN, "max_age": 40}}, "12"),  # P-1 is 40 on the first of the two dates
    ({"start": {**METFORMIN, "max_age": 90}}, "12"),
    ({"start": {**METFORMIN, "on_or_after": "2015-05-01"}}, "124"),
    ({"start": {**METFORMIN, "on_or_after": "2015-05-02"}}, ""),
    ({"start": {**METFORMIN, "before": "2015-05-01"}}, ""),
    ({"start": {**METFORMIN, "before": "2015-05-02"}}, "124"),
    ({"start": {"diagnosis": "44054006"}}, "1"),  # a start needs a date
    ({"start": {"drug": ["222", "metformin"], "max_age": 40}}, "12"),
    ({"start": {"drug": ["glipizide", "222"]}}, "23"),
    ({"start": LAB}, "123"),
    ({"start": {**LAB, "above": 5.7}}, "12"),
    ({"start": {**LAB, "below": 6}}, "12"),
    ({"start": {**LAB, "above": 5.8, "at_most": 7}}, "1"),
    ({"start": {**LAB, "above": 5.7, "min_age": 17}}, "1"),  # P-2 is 16 on the first high result
    ({"start": {**LAB, "below": 6, "min_age": 17}}, "12"),  # the first low one is later, at 17
    ({"start": {"lab": "72166-2", "is": "Never smoker"}}, "3"),
    # P-1 is above 6 on 1 May and 5.7 on 31 May. P-2 is 9.0 on 30 April and 5.8 on 2 May.
    ({"start": {**LAB, "above": 6}, "has": [{**LAB, "below": 6, "when": "after"}]}, "12"),
    ({"start": {**LAB, "below": 6}, "has": [{**LAB, "above": 6, "when": "after"}]}, ""),
    ({"start": {**LAB, "above": 6}, "has": [{"drug": "metformin", "when": "after"}]}, "12"),
    ({"start": {**LAB, "above": 6}, "has": [{"drug": "metformin", "when": "after", "within_days": 1}]}, "2"),
    ({"has": [{"lab": "72166-2"}]}, "34"),
    ({"has": [{"lab": "72166-2", "is": "Never smoker"}]}, "3"),
    ({"patient": {"sex": "F"}}, "13"),
    ({"patient": {"sex": "F", "race": "black"}}, "1"),
    ({"has": [{"diagnosis": "44054006"}]}, "12"),  # a blank date still counts on any date
    ({"has": [{"diagnosis": "44054006", "absent": True}]}, "34"),
    ({"has": [{"diagnosis": "44054006", "min_age": 0}]}, "1"),
    ({"start": METFORMIN, "has": [{"diagnosis": "44054006", "when": "before"}]}, "1"),
    ({"has": [{"drug": ["glipizide", "222"]}]}, "23"),
    ({"has": [LAB]}, "123"),
    ({"has": [{**LAB, "above": 5.7}]}, "12"),
    ({"has": [{**LAB, "above": 7}]}, "2"),
    ({"has": [{**LAB, "at_least": 7}]}, "12"),
    ({"has": [{**LAB, "below": 5.8}]}, "1"),
    ({"has": [{**LAB, "at_most": 5.8}]}, "12"),
    ({"has": [{**LAB, "above": 5.8, "below": 9}]}, "1"),  # both limits on one row
    (with_start(when="after"), "12"),
    (with_start(when="after", above=5.7), "2"),
    (with_start(when="on_or_after", above=5.8), "1"),
    (with_start(when="before"), "2"),
    (with_start(when="on_or_before"), "12"),
    (with_start(when="after", within_days=29), "2"),
    (with_start(when="after", within_days=30), "12"),
    (with_start(when="before", within_days=1), "2"),
    (with_start(when="after", above=5.7, absent=True), "14"),
    ({"has": [{**LAB, "min_times": 2}]}, "12"),
    ({"has": [{**LAB, "below": 6, "min_times": 2}]}, ""),  # P-1 has two rows on one date
    ({"has": [{"diagnosis": "44054006"}, {**LAB, "above": 7}]}, "2"),
    ({"has": [{"diagnosis": "99999999"}]}, ""),
])
def test_who_matches(store, raw, expected):
    assert patients(store, parse(raw, False)) == {f"P-{number}" for number in expected}


def test_everyone_and_another_schema(store):
    assert everyone(store) == {"P-1", "P-2", "P-3", "P-4"}
    store.execute("CREATE SCHEMA truth")
    for table in ("patients", "medications", "observations"):
        store.execute(f"CREATE TABLE truth.{table} AS FROM main.{table} WHERE patient_id = 'P-2'")
    assert everyone(store, "truth") == {"P-2"}
    assert patients(store, parse(with_start(when="after"), True), "truth") == {"P-2"}


def test_dates_that_leave_no_day_are_invalid():
    with pytest.raises(BadQuestion) as wrong:
        parse({"start": {"drug": "metformin", "on_or_after": "2016-01-01", "before": "2016-01-01"}}, False)
    assert "leaves no day" in str(wrong.value.problems)
