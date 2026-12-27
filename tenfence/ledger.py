"""Remembers each study's questions, and ties counting and the guard together."""

import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from itertools import takewhile
from pathlib import Path

from tenfence.count import everyone, patients
from tenfence.guard import check
from tenfence.question import BadQuestion, Question, english, key, parse
from tenfence.settings import Settings, Stop

CLOSED = "This study has used all its questions. Earlier questions still work."
CHANGED = "The rules changed after answers were given. Start a new study with --study NAME."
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
    with open_ledger(ledger_path) as db:
        # Take the write lock now, so no other request can answer between our check and our save.
        # Closing without a commit undoes everything, so a crash never leaves half a record.
        db.execute("BEGIN IMMEDIATE")
        saved = saved_questions(db, study, dataset_id)
        answered = answered_groups(saved.values(), con, dates_shifted)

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


def explain(raw: dict, con, study: str, ledger_path: Path, settings: Settings) -> list[str]:
    """Say why a question was refused, line by line, for the owner only. This saves nothing."""
    dataset_id, dates_shifted = store_info(con)
    question = parse(raw, dates_shifted)
    with open_ledger(ledger_path) as db:
        saved = saved_questions(db, study, dataset_id)
    # Use only the answers given before this question, or it would be a repeat of itself.
    earlier = list(takewhile(lambda row: row["question_key"] != key(question), saved.values()))
    earlier = [row for row in earlier if row["status"] == "answered"]
    groups = [everyone(con), *answered_groups(earlier, con, dates_shifted), patients(con, question)]
    finding = check(groups[0], groups[1:-1], groups[-1], settings.min_count)
    if finding is None:
        return ["No rule refuses this question."]

    names = ["everyone", *(english(parse_saved(row, dates_shifted)) for row in earlier), "this question"]
    total, mix = finding.total, finding.mix
    if finding.rule == "too_many_mixes":
        return ["This study has too many different answers to check in full. Start a new one with --study NAME."]
    if finding.rule == "small_group":
        return [f"This group has {total} people, and the limit is {settings.min_count}."]
    if finding.rule == "near_repeat":
        return [f"{total} {'person is' if total == 1 else 'people are'} in only one of these two groups:",
                *(f"{len(groups[number])}  {names[number]}" for _, number in mix)]
    sum_lines = [f"{'+' if weight > 0 else ''}{weight} x {len(groups[number])}  {names[number]}"
                 for weight, number in mix]
    if total == 0:
        return ["Earlier answers already give this count, because this sum is always 0:", *sum_lines]
    return [f"This sum leaves {total}, and it counts nobody below zero:", *sum_lines]


@contextmanager
def open_ledger(path: Path):
    """Open the ledger, and make it on first use."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=WAIT, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS asked (
            study TEXT, dataset_id TEXT, question_key TEXT, question_json TEXT, status TEXT,
            count INTEGER, asked_at TEXT, PRIMARY KEY (study, dataset_id, question_key))""")
        yield db


def refusal(settings: Settings) -> str:
    """The one message for every refusal, so it never shows which rule fired."""
    return (f"No count given. This answer could point to fewer than {settings.min_count} people, "
            "alone or with earlier answers, or earlier answers already settle it.")


def store_info(con) -> tuple[str, bool]:
    return con.execute("SELECT dataset_id, dates_shifted FROM build_info").fetchone()


def saved_questions(db, study: str, dataset_id: str) -> dict[str, sqlite3.Row]:
    """Return this study's questions by key, in the order they were asked."""
    rows = db.execute("SELECT * FROM asked WHERE study = ? AND dataset_id = ? ORDER BY rowid",
                      [study, dataset_id])
    return {row["question_key"]: row for row in rows}


def parse_saved(row: sqlite3.Row, dates_shifted: bool) -> Question:
    """Read a saved question again. The rules changed if it is no longer valid."""
    try:
        return parse(json.loads(row["question_json"]), dates_shifted)
    except BadQuestion:  # such as a lab that is no longer in units.csv
        raise Stop(CHANGED)


def answered_groups(rows, con, dates_shifted: bool) -> list[frozenset]:
    """Run the answered questions again, and stop if any count is no longer the same."""
    groups = []
    for row in rows:
        if row["status"] == "answered":
            groups.append(patients(con, parse_saved(row, dates_shifted)))
            if len(groups[-1]) != row["count"]:
                raise Stop(CHANGED)
    return groups


def answers_left(saved: dict, settings: Settings) -> int:
    """Return how many new answers the study may still get, or 0 when it is closed."""
    statuses = [row["status"] for row in saved.values()]
    if statuses.count("refused") >= settings.max_refusals:
        return 0
    return max(0, settings.max_answers - statuses.count("answered"))
