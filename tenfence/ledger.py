"""Remembers each study's questions, and ties counting and the guard together."""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from tenfence.count import everyone, patients
from tenfence.guard import Finding, check
from tenfence.question import BadQuestion, english, key, parse
from tenfence.settings import Settings, Stop

CLOSED = "This study has used all its questions. Earlier questions still work."
WAIT = 120  # seconds one request waits for its turn


@dataclass(frozen=True)
class Reply:
    """What a researcher sees."""

    status: str  # "answered", "refused" or "closed"
    count: int | None
    question: str
    message: str | None  # None when answered
    answers_left: int


def ask(raw: dict, con, study: str, ledger_path: Path, settings: Settings) -> Reply:
    """Answer or refuse one question, and save the result before replying."""
    dataset_id, dates_shifted = store_info(con)
    question = parse(raw, dates_shifted)
    this_key = key(question)
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    # Closing without a commit undoes everything, so a crash never leaves half a record.
    with closing(sqlite3.connect(ledger_path, timeout=WAIT, isolation_level=None)) as db:
        # Take the write lock now, so no other request can answer between our check and our save.
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS asked (
            study TEXT, dataset_id TEXT, question_key TEXT, question_json TEXT, status TEXT,
            count INTEGER, asked_at TEXT, PRIMARY KEY (study, dataset_id, question_key))""")
        saved = saved_questions(db, study, dataset_id)
        answered = answered_groups(saved, con, dates_shifted)

        if this_key in saved:
            status, count = saved[this_key]["status"], saved[this_key]["count"]
        elif answers_left(saved, settings) == 0:
            return Reply("closed", None, english(question), CLOSED, 0)
        else:
            group = patients(con, question)
            refused = check(everyone(con), answered, group, settings.min_count)
            status, count = ("refused", None) if refused else ("answered", len(group))
            db.execute("INSERT INTO asked VALUES (?, ?, ?, ?, ?, ?, ?)", [
                study, dataset_id, this_key, json.dumps(raw, default=str), status, count,
                datetime.now().isoformat(timespec="seconds")])
            saved = saved_questions(db, study, dataset_id)
        db.execute("COMMIT")
    message = refusal(settings) if status == "refused" else None
    return Reply(status, count, english(question), message, answers_left(saved, settings))


def explain(
    raw: dict, con, study: str, ledger_path: Path, settings: Settings
) -> Finding | None:
    """Work out again why a question was refused, for the owner only, and save nothing."""
    dataset_id, dates_shifted = store_info(con)
    question = parse(raw, dates_shifted)
    with closing(sqlite3.connect(ledger_path)) as db:
        saved = saved_questions(db, study, dataset_id)
    # Use only the answers given before this question, or it would be a repeat of itself.
    earlier = {}
    for saved_key, row in saved.items():
        if saved_key == key(question):
            break
        earlier[saved_key] = row
    answered = answered_groups(earlier, con, dates_shifted)
    return check(everyone(con), answered, patients(con, question), settings.min_count)


def refusal(settings: Settings) -> str:
    """The one message for every refusal, so it never shows which rule fired."""
    return (f"No count given. This answer could point to fewer than {settings.min_count} people, "
            "alone or with earlier answers, or earlier answers already settle it.")


def store_info(con) -> tuple[str, bool]:
    return con.execute("SELECT dataset_id, dates_shifted FROM build_info").fetchone()


def saved_questions(db, study: str, dataset_id: str) -> dict[str, sqlite3.Row]:
    """Return this study's questions by key, in the order they were asked."""
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT * FROM asked WHERE study = ? AND dataset_id = ? ORDER BY rowid",
                      [study, dataset_id])
    return {row["question_key"]: row for row in rows}


def answered_groups(saved: dict, con, dates_shifted: bool) -> list[frozenset]:
    """Run the answered questions again, and stop if any count is no longer the same."""
    groups = []
    for row in saved.values():
        if row["status"] == "answered":
            try:
                group = patients(con, parse(json.loads(row["question_json"]), dates_shifted))
            except BadQuestion:  # such as a lab that is no longer in units.csv
                group = None
            if group is None or len(group) != row["count"]:
                raise Stop("The rules changed after answers were given. "
                           "Start a new study with --study NAME.")
            groups.append(group)
    return groups


def answers_left(saved: dict, settings: Settings) -> int:
    """Return how many new answers the study may still get, or 0 when it is closed."""
    statuses = [row["status"] for row in saved.values()]
    if statuses.count("refused") >= settings.max_refusals:
        return 0
    return max(0, settings.max_answers - statuses.count("answered"))
