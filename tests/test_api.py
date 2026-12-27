"""The web routes, plan section 6.3, and the attack that the replay shows."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from tenfence import api
from tenfence.attack import as_text, attack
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


def test_questions(client, research_question):
    assert client.get("/questions").json()["metformin.toml"] == research_question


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
