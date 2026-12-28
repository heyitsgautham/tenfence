"""The web routes, and the attack that the replay shows."""

import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from tenfence import api
from tenfence.attack import as_text, attack
from tenfence.question import HAS_FIELDS, START_FIELDS, WHEN, parse
from tenfence.settings import PACKAGE, Stop

WOMEN = {"patient": {"sex": "F"}}
MEN = {"patient": {"sex": "M"}}


@pytest.fixture
def client(tiny_store, tmp_path, settings):
    """A web app over 25 women and 15 men."""
    for number in range(40):
        tiny_store.execute(
            "INSERT INTO patients (patient_id, sex) VALUES (?, ?)",
            [f"P-{number:02}", "F" if number < 25 else "M"],
        )
    app = api.make_app(tiny_store, "main", tmp_path / "ledger.db", settings)
    return TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False)


@pytest.fixture(scope="module")
def steps(settings):
    return attack(None, settings)


def test_answered_reply(client):
    reply = client.post("/count", json=WOMEN)
    assert reply.status_code == 200
    assert reply.json() == {
        "status": "answered", "count": 25, "question": "Patients who are female.", "answers_left": 14,
    }


def test_refused_reply_hides_the_reason(client):
    client.post("/count", json=WOMEN)
    reply = client.post("/count", json=MEN)  # everyone minus the women already gives this
    assert reply.status_code == 200
    assert reply.json().keys() == {"status", "count", "question", "message", "answers_left"}
    assert reply.json()["status"] == "refused"
    assert reply.json()["count"] is None


def test_asked_lists_the_study_so_far(client):
    assert client.get("/asked").json() == {"asked": [], "answers_left": 15}
    for question in (WOMEN, MEN, WOMEN):  # the repeat adds nothing
        client.post("/count", json=question)
    assert client.get("/asked").json() == {
        "asked": [
            {"question": "Patients who are male.", "status": "refused", "count": None},
            {"question": "Patients who are female.", "status": "answered", "count": 25},
        ],
        "answers_left": 14,
    }


@pytest.mark.parametrize("body", [
    '{"start": {"drug": "Rosa Planted"}}',
    '{"Rosa Planted": 1}',
    '["Rosa Planted"]',
    '"Rosa Planted"',
    '{"start": Rosa Planted',
    b'{"Rosa Planted": "\xff"}',
    '{"Rosa Planted": ' + "[" * 60_000,
    '{"start": {"min_age": ' + "9" * 5000 + "}}",
    '{"start": {"drug": "Rosa \\ud800"}}',
    "",
])
def test_bad_question_is_never_repeated(client, body):
    reply = client.post("/count", content=body, headers={"Content-Type": "application/json"})
    assert reply.status_code == 400
    assert reply.json()["status"] == "invalid"
    assert "Rosa" not in reply.text


def test_crash_says_nothing(client, monkeypatch):
    def crash(*args):
        raise ValueError("could not convert Rosa Planted")

    monkeypatch.setattr(api, "ask", crash)
    reply = client.post("/count", json=WOMEN)
    assert (reply.status_code, reply.json()) == (500, {"status": "error"})


def test_changed_rules_reach_the_reader(client, monkeypatch):
    def stop(*args):
        raise Stop("The rules changed.")

    monkeypatch.setattr(api, "ask", stop)
    reply = client.post("/count", json=WOMEN)
    assert (reply.status_code, reply.json()) == (409, {"status": "stopped", "message": "The rules changed."})


@pytest.mark.parametrize("took, total", [(0.0, 1), (0.07, 1), (0.99, 1), (1.2, 2), (2.5, 3)])
def test_every_count_takes_whole_steps_and_waits_outside_the_lock(
        took, total, tiny_store, tmp_path, settings, monkeypatch):
    now, waits, ledger = [100.0], [], tmp_path / "ledger.db"
    real_ask = api.ask

    def slow_ask(*args):
        now[0] += took
        return real_ask(*args)

    def sleep(seconds):
        waits.append(seconds)
        with sqlite3.connect(ledger, timeout=0) as db:
            db.execute("BEGIN IMMEDIATE")  # fails if the request still holds the lock

    monkeypatch.setattr(api, "ask", slow_ask)
    monkeypatch.setattr(api, "monotonic", lambda: now[0])
    monkeypatch.setattr(api, "sleep", sleep)
    app = api.make_app(tiny_store, "main", ledger, replace(settings, min_reply_seconds=1.0))
    reply = TestClient(app, base_url="http://127.0.0.1").post("/count", json=WOMEN)
    assert reply.json()["status"] == "refused"
    assert took + sum(waits) == pytest.approx(total)


def test_asked_waits_for_a_held_reply(tiny_store, tmp_path, settings, monkeypatch):
    # Without this, a new line in /asked would show how long the count really took.
    app = api.make_app(tiny_store, "main", tmp_path / "ledger.db", replace(settings, min_reply_seconds=1.0))
    client = TestClient(app, base_url="http://127.0.0.1")
    lists = []
    reader = Thread(target=lambda: lists.append(client.get("/asked").json()["asked"]))

    def sleep(seconds):
        reader.start()
        reader.join(timeout=0.3)
        assert lists == []

    monkeypatch.setattr(api, "sleep", sleep)
    assert client.post("/count", json=WOMEN).status_code == 200
    reader.join(timeout=10)
    assert len(lists[0]) == 1


def test_requests_at_once(client):
    with ThreadPoolExecutor(10) as pool:
        replies = list(pool.map(lambda body: client.post("/count", json=body).json(), [WOMEN, MEN] * 10))
    # Whichever comes first gets its count, and the other is settled by it.
    assert len({reply["count"] for reply in replies}) == 2
    assert {reply["answers_left"] for reply in replies} == {14}


def test_other_websites_are_kept_out(client):
    assert client.get("/asked", headers={"Host": "evil.example"}).status_code == 400
    reply = client.get("/asked", headers={"Origin": "https://evil.example"})
    assert not [name for name in reply.headers if name.startswith("access-control")]
    # A form on another site can send only plain text, so plain text must not count as a question.
    plain = client.post("/count", content='{"patient": {"sex": "F"}}', headers={"Content-Type": "text/plain"})
    assert plain.status_code == 400


def test_page_works_offline(client):
    assert client.get("/").status_code == 200
    page = (PACKAGE / "page.html").read_text("utf-8")
    assert "http:" not in page and "https:" not in page
    for weight in ("Regular", "Bold"):
        path = f"/fonts/AtkinsonHyperlegible-{weight}.woff2"
        assert path in page and client.get(path).status_code == 200


def test_a_body_that_is_too_long_or_has_no_length_is_refused(client):
    def pieces():
        yield b'{"patient": '
        yield b'{"sex": "F"}}'

    for body in ('{"patient": {"sex": "' + "F" * 64 * 1024 + '"}}', pieces()):
        reply = client.post("/count", content=body, headers={"Content-Type": "application/json"})
        assert reply.status_code == 413
        assert reply.json().keys() == {"status", "problems"}
    padded = '{"patient": {"sex": "F"}}'.ljust(64 * 1024)
    assert client.post("/count", content=padded, headers={"Content-Type": "application/json"}).json()["count"] == 25


def test_the_page_has_plain_words_for_each_of_its_fields(client):
    bad = {"start": {"drug": "x", "min_age": "x"}, "has": [{"diagnosis": "44054006"}, {"lab": "4548-4", "above": "x"}]}
    problems = client.post("/count", json=bad).json()["problems"]
    page = (PACKAGE / "page.html").read_text("utf-8")
    assert len(problems) == 3
    for problem in problems:
        assert f'"{problem.split(" ")[0]}": "The ' in page


def test_the_lists_hold_only_shipped_names_and_every_one_can_be_asked(client, tiny_store):
    tiny_store.execute("INSERT INTO conditions (patient_id, code) VALUES ('P-00', '99999999')")
    lists = client.get("/lists").json()
    assert "99999999" not in str(lists) and "QALY" not in str(lists["lab"])
    assert lists["calendar"] is False
    assert {"code": "44054006", "name": "type 2 diabetes"} in lists["diagnosis"]
    assert min(len(lists[kind]) for kind in ("diagnosis", "drug", "lab")) > 100
    for kind in ("diagnosis", "drug", "lab"):
        for item in lists[kind]:
            parse({"has": [{kind: item["code"]}]}, True)
    for lab in lists["lab"]:
        assert lab["number"] or lab["texts"]
        for limit in [{"above": 1}] * lab["number"] + [{"is": text} for text in lab["texts"]]:
            parse({"start": {"lab": lab["code"], **limit}}, True)
    for field in ("sex", "race", "ethnicity"):
        for value in lists[field]:
            parse({"patient": {field: value}}, True)


def test_the_form_knows_every_choice_and_field_of_a_question(client):
    page = (PACKAGE / "page.html").read_text("utf-8")
    for name in [*WHEN, *HAS_FIELDS, *START_FIELDS]:
        assert re.search(rf"\b{name}\b", page), name


def test_an_unknown_address_has_our_own_error_shape(client):
    reply = client.get("/zebra")
    assert (reply.status_code, reply.json()) == (404, {"status": "error"})


def test_asked_still_lists_a_calendar_question_after_a_rebuild_with_shifted_dates(client, tiny_store):
    tiny_store.execute("UPDATE build_info SET dates_shifted = false")
    tiny_store.execute("""INSERT INTO medications (patient_id, generics, start_date)
                          SELECT patient_id, ['metformin'], '2015-05-01' FROM patients WHERE sex = 'F'""")
    calendar = {"start": {"drug": "metformin", "before": "2016-01-01"}}
    assert client.post("/count", json=calendar).json()["count"] == 25
    tiny_store.execute("UPDATE build_info SET dates_shifted = true")
    asked = client.get("/asked")
    assert asked.status_code == 200
    assert asked.json()["asked"][0]["question"] == "Patients who started metformin before 2016-01-01."
    assert client.post("/count", json=WOMEN).status_code == 409


def test_demo_route_needs_the_demo(client, tiny_store, tmp_path, settings, steps):
    assert client.get("/demo/attack").status_code == 404
    app = api.make_app(tiny_store, "main", tmp_path / "ledger.db", settings, steps)
    assert TestClient(app, base_url="http://127.0.0.1").get("/demo/attack").json() == steps


def test_attack_beats_the_simple_rule_and_not_tenfence(steps):
    def learned(name, side):
        facts = [step[side]["learned"] for step in steps[name]]
        return {fact["line"]: fact["text"] for fact in facts if fact}

    assert learned("pairs", "simple") == {
        "Left over": "1 person", "Sex": "Woman", "Age at start": "40", "Stroke": "Yes", "Heart disease": "Yes",
    }
    assert learned("three", "simple") == {"Left over": "1 person"}
    assert learned("pairs", "tenfence") == learned("three", "tenfence") == {}
    # Both sides answer the first question, and only the simple rule answers them all.
    for name in ("pairs", "three"):
        assert steps[name][0]["simple"]["count"] == steps[name][0]["tenfence"]["count"] >= 10
        assert all(step["simple"]["count"] >= 10 for step in steps[name])
        assert steps[name][-1]["tenfence"]["count"] is None
    assert "Given away by Tenfence\n    Nothing" in as_text(steps)


def test_attack_needs_one_person_left_over(tiny_store, tmp_path, settings):
    tiny_store.close()
    with pytest.raises(Stop, match="differ by one person"):
        attack(tmp_path, settings)
