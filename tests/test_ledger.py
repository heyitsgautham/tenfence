"""The lock, repeats, budget and equal refusals, plan sections 5.12 to 5.15."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from itertools import combinations

import pytest

from tenfence import ledger
from tenfence.ledger import CLOSED, ask, explain
from tenfence.question import LABS, BadQuestion
from tenfence.settings import Settings, Stop


def about(code):
    return {"has": [{"diagnosis": str(code)}]}


def add_group(con, code, first, last):
    """Give the patients from first up to last a diagnosis, so about(code) counts them."""
    con.execute("""INSERT INTO conditions (patient_id, code)
                   SELECT 'P-' || n, ? FROM range(?, ?) AS numbers(n)""", [str(code), first, last])


@pytest.fixture
def study(tiny_store, tmp_path, settings):
    """A store with 300 patients, and a function that asks it one question."""
    tiny_store.execute("INSERT INTO patients (patient_id) SELECT 'P-' || n FROM range(300) AS numbers(n)")

    def put(raw, name="main", limits=settings, how=ask):
        return how(raw, tiny_store, name, tmp_path / "new" / "ledger.db", limits)

    put.con, put.path = tiny_store, tmp_path / "new" / "ledger.db"
    return put


def records(study):
    with sqlite3.connect(study.path) as db:
        return db.execute("SELECT question_json, status, count FROM asked ORDER BY rowid").fetchall()


def test_the_three_question_example(study):
    add_group(study.con, 100001, 1, 66)  # everyone above 5.8
    add_group(study.con, 100002, 0, 27)  # women above 5.7
    add_group(study.con, 100003, 27, 66)  # men above 5.7
    replies = [study(about(code)) for code in (100001, 100002, 100003)]
    assert [(reply.status, reply.count, reply.answers_left) for reply in replies] == [
        ("answered", 65, 14), ("answered", 27, 13), ("refused", None, 13)]
    assert replies[0].message is None
    assert replies[2].message == (
        "No count given. This answer could point to fewer than 10 people, alone or with earlier "
        "answers, or earlier answers already settle it.")


def test_every_refusal_looks_the_same(study):
    add_group(study.con, 100000, 0, 100)
    add_group(study.con, 100001, 0, 100)  # differs by nobody
    add_group(study.con, 100002, 0, 105)  # differs by 5 people
    add_group(study.con, 100003, 0, 3)  # 3 people, and nobody at all has 100004
    add_group(study.con, 100005, 100, 300)  # everyone else, which the first answer settles
    study(about(100000))
    replies = [study(about(code)) for code in range(100001, 100006)]
    same = {replace(reply, question=reply.question.replace(str(code), ""))
            for code, reply in zip(range(100001, 100006), replies)}
    assert len(same) == 1
    # The ledger must not say more than the reply does.
    assert {row[1:] for row in records(study)[1:]} == {("refused", None)}


def test_a_repeat_gives_the_same_reply_and_costs_nothing(study):
    add_group(study.con, 100001, 0, 50)
    add_group(study.con, 100002, 0, 52)
    first, refused = study(about(100001)), study(about(100002))
    same_question = {"has": [{"when": "any", "diagnosis": ["100001", "100001"]}]}
    assert study(same_question) == first
    assert study(about(100002)) == refused
    assert len(records(study)) == 2


def test_the_study_closes_after_its_answers_and_repeats_still_work(study, settings):
    for i in range(4):
        add_group(study.con, 100000 + i, i * 20, i * 20 + 40)
    limits = replace(settings, max_answers=2)
    replies = [study(about(100000 + i), limits=limits) for i in range(4)]
    assert [(reply.status, reply.answers_left) for reply in replies] == [
        ("answered", 1), ("answered", 0), ("closed", 0), ("closed", 0)]
    assert (replies[2].count, replies[2].message) == (None, CLOSED)
    assert study(about(100000), limits=limits).count == 40
    assert len(records(study)) == 2


def test_the_study_closes_after_its_refusals(study, settings):
    add_group(study.con, 100009, 0, 50)
    limits = replace(settings, max_refusals=2)
    statuses = [study(about(code), limits=limits).status for code in (100001, 100002, 100009)]
    assert statuses == ["refused", "refused", "closed"]


def test_studies_and_data_sets_are_separate(study):
    add_group(study.con, 100001, 0, 50)
    add_group(study.con, 100002, 0, 52)
    study(about(100001))
    assert study(about(100002)).status == "refused"
    assert study(about(100002), name="other").status == "answered"
    study.con.execute("UPDATE build_info SET dataset_id = 'another folder'")
    assert study(about(100002)).status == "answered"


def test_changed_rules_stop_the_study(study):
    add_group(study.con, 100001, 0, 50)
    study(about(100001))
    add_group(study.con, 100001, 50, 51)
    for raw in (about(100001), about(100002)):
        with pytest.raises(Stop, match="--study NAME"):
            study(raw)
    assert len(records(study)) == 1


def test_an_old_question_that_is_no_longer_valid_stops_the_study(study, monkeypatch):
    study.con.execute("""INSERT INTO observations (patient_id, code, value)
                         SELECT 'P-' || n, '4548-4', 6 FROM range(50) AS numbers(n)""")
    study({"has": [{"lab": "4548-4", "above": 5}]})
    monkeypatch.delitem(LABS, "4548-4")
    with pytest.raises(Stop, match="--study NAME"):
        study(about(100001))


def test_a_bad_question_is_not_recorded(study):
    with pytest.raises(BadQuestion):
        study({"has": [{"drug": "zebra"}]})
    assert not study.path.exists()


def test_a_crash_gives_no_reply_and_leaves_no_record(study, monkeypatch):
    add_group(study.con, 100001, 0, 50)
    study(about(100001))

    def crash(*_):
        raise RuntimeError
    monkeypatch.setattr(ledger, "check", crash)
    with pytest.raises(RuntimeError):
        study(about(100002))
    monkeypatch.undo()
    assert len(records(study)) == 1
    assert study(about(100001)).count == 50  # and the lock is free again


def test_explain_uses_only_the_earlier_answers_and_saves_nothing(study):
    for code, first, last in [(100001, 1, 66), (100002, 0, 27), (100003, 27, 66), (100004, 100, 200)]:
        add_group(study.con, code, first, last)
        study(about(code))
    before = records(study)
    finding = study(about(100003), how=explain)
    assert (finding.rule, finding.group_size) == ("adds_up", 1)
    assert finding.mix == [(-1, 1), (1, 2), (1, 3)]
    assert study(about(100001), how=explain) is None
    assert study(about(100004), how=explain) is None
    assert study(about(100999), how=explain).rule == "small_group"
    assert records(study) == before


def test_20_requests_at_once_never_answer_two_close_questions(study, settings, tmp_path):
    # Each group holds 3 more people than the one before, so fewer than 4 steps apart is too close.
    for i in range(20):
        add_group(study.con, 100000 + i, 0, 40 + 3 * i)

    def request(i):
        return ask(about(100000 + i), study.con.cursor(), "main", study.path, settings)

    with ThreadPoolExecutor(20) as pool:
        replies = list(pool.map(request, range(20)))
    counts = [reply.count for reply in replies if reply.status == "answered"]
    assert len(counts) >= 2
    assert all(abs(a - b) >= settings.min_count for a, b in combinations(counts, 2))
    assert len(records(study)) == 20
    assert {reply.status for reply in replies} == {"answered", "refused"}
