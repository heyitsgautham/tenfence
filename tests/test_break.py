"""The bad inputs, plan section 7.4."""

import pytest
from conftest import AS_OF

from tenfence import broken
from tenfence.build import build
from tenfence.count import patients
from tenfence.madeup import DIABETES, HBA1C, HEART_DISEASE, STROKE, hero_people
from tenfence.question import parse
from tenfence.store import open_store


@pytest.fixture(scope="module")
def cases(settings):
    return broken.run_cases(settings)


def test_every_bad_input_gets_the_expected_response(cases):
    assert len(cases) == 14
    assert [case for case in cases if not case.passed] == []


def test_the_printed_cases_hold_no_name_or_id(cases):
    printed = str(cases)
    assert "Firstname" not in printed
    assert "0000-4000" not in printed  # part of every made-up raw ID


@pytest.fixture(scope="module")
def hero_store(tmp_path_factory, settings):
    place = tmp_path_factory.mktemp("hero")
    (place / "data").mkdir()
    hero_people(place / "data")
    build(place / "data", place / "out", place / "key", AS_OF, True, settings)
    with open_store(place / "out", settings) as con:
        yield con


def test_the_bad_questions_do_point_at_one_person(hero_store):
    groups = [[patients(hero_store, parse(question, dates_shifted=True)) for question in questions]
              for _, _, questions in broken.BAD_QUESTIONS]
    (one,), (above_57, above_58), (everyone_58, women, men) = groups
    assert len(one) == 1
    assert above_57 - above_58 == one and above_58 < above_57
    assert len(women) + len(men) - len(everyone_58) == 1


@pytest.mark.parametrize("extra, same_after", [
    ({}, False),
    ({"patient": {"sex": "F"}}, False),
    ({"patient": {"sex": "M"}}, True),
    ({"start": {"drug": "metformin", "min_age": 40}}, False),
    ({"start": {"drug": "metformin", "min_age": 41}}, True),
    ({"diagnosis": STROKE[0]}, False),
    ({"diagnosis": HEART_DISEASE[0]}, False),
])
def test_the_simple_rule_would_answer_every_hero_question(extra, same_after, hero_store):
    counts = []
    for cutoff in [5.7, 5.8]:
        has = [{"diagnosis": DIABETES[0]}, {"lab": HBA1C[0], "above": cutoff, "when": "after"}]
        if "diagnosis" in extra:
            has.append(extra)
        question = {"start": {"drug": "metformin", "min_age": 18}, "has": has}
        if "diagnosis" not in extra:
            question |= extra
        counts.append(len(patients(hero_store, parse(question, dates_shifted=True))))
    assert min(counts) >= 10
    assert counts[0] - counts[1] == (0 if same_after else 1)
