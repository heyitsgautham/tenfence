"""The bad inputs, and proof that `verify` and `break` can fail."""

import plain_check
import pytest
from conftest import AS_OF

from tenfence import broken, cli


@pytest.fixture(scope="module")
def cases(settings):
    return broken.run_cases(settings)


def test_every_bad_input_gets_the_expected_response(cases):
    assert len(cases) == 16
    assert [(case.bad_input, case.actual) for case in cases] == [
        (case.bad_input, case.expected) for case in cases]
    assert all(case.passed for case in cases)


def test_the_printed_cases_hold_no_name_or_id(cases):
    printed = str(cases)
    for secret in ["Firstname", "0000-4000", "999-00"]:  # part of every made-up name, ID and SSN
        assert secret not in printed


def test_break_fails_when_one_response_is_wrong(monkeypatch, capsys):
    bad_input, _, questions = broken.BAD_QUESTIONS[0]
    monkeypatch.setattr(broken, "BAD_QUESTIONS", [(bad_input, "answered", questions)])
    assert cli.main(["break"]) == 2
    assert capsys.readouterr().out.count("FAILED") == 1


def test_verify_passes_when_the_programs_agree(edge_folder, capsys):
    assert cli.main(["verify", "--data", str(edge_folder), "--as-of", str(AS_OF)]) == 0
    assert "NOT" not in capsys.readouterr().out


def test_verify_fails_when_the_answers_differ(edge_folder, monkeypatch, capsys):
    monkeypatch.setattr(plain_check, "HBA1C", "0-0")
    assert cli.main(["verify", "--data", str(edge_folder), "--as-of", str(AS_OF)]) == 2
    printed = capsys.readouterr().out
    assert "Rows per file   match" in printed
    assert "Answer          DO NOT MATCH" in printed


def test_verify_fails_when_the_row_counts_differ(edge_folder, monkeypatch, capsys):
    check = plain_check.check

    def lose_a_row(folder, as_of):
        answer, rows = check(folder, as_of)
        return answer, rows | {"medications": rows["medications"] - 1}

    monkeypatch.setattr(plain_check, "check", lose_a_row)
    assert cli.main(["verify", "--data", str(edge_folder), "--as-of", str(AS_OF)]) == 2
    printed = capsys.readouterr().out
    assert "Rows per file   DO NOT MATCH" in printed
    assert "Answer          both 14, and they match" in printed


def test_verify_fails_when_the_programs_count_other_people(edge_folder, monkeypatch, capsys):
    check = plain_check.check

    def swap_one(folder, as_of):
        found, rows = check(folder, as_of)
        return set(list(found)[1:]) | {"somebody else"}, rows

    monkeypatch.setattr(plain_check, "check", swap_one)
    assert cli.main(["verify", "--data", str(edge_folder), "--as-of", str(AS_OF)]) == 2
    assert "Answer          DO NOT MATCH" in capsys.readouterr().out
