"""The web page and its routes."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from tenfence.ledger import answers_left, ask, saved_questions, store_info
from tenfence.question import BadQuestion, english, parse, read_file
from tenfence.settings import PACKAGE, QUESTIONS, Settings, Stop

# What /docs fills in for the reader to try.
EXAMPLE = {
    "start": {"drug": "metformin", "min_age": 18},
    "has": [{"diagnosis": "44054006"}, {"lab": "4548-4", "above": 5.7, "when": "after"}],
}


def make_app(
    con, study: str, ledger_path: Path, settings: Settings, demo: dict | None = None
) -> FastAPI:
    """Return the web app, which has /demo/attack only when demo holds the attack steps."""
    app = FastAPI(title="Tenfence")
    # Refuse other host names, so a website can't point its own name at this computer and read counts.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.mount("/fonts", StaticFiles(directory=PACKAGE / "fonts"))

    @app.get("/", include_in_schema=False)
    def page():
        return FileResponse(PACKAGE / "page.html")

    # These are plain functions and not async, so a slow count never blocks another request.
    @app.post("/count")
    def count(question: dict = Body(examples=[EXAMPLE])):
        # A cursor per request, because one DuckDB connection is not safe across threads.
        with con.cursor() as cursor:
            reply = vars(ask(question, cursor, study, ledger_path, settings)).copy()
        if reply["status"] == "answered":
            del reply["message"]
        return reply

    @app.get("/asked")
    def asked():
        """The questions this study already asked, newest first, for the page's list."""
        with con.cursor() as cursor:
            dataset_id, dates_shifted = store_info(cursor)
        # Before the first question there is no ledger yet, so look at an empty one in memory.
        with closing(sqlite3.connect(ledger_path if ledger_path.exists() else ":memory:")) as db:
            started = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'asked'").fetchone()
            saved = saved_questions(db, study, dataset_id) if started else {}
        past = [
            {"question": english(parse(json.loads(row["question_json"]), dates_shifted)),
             "status": row["status"], "count": row["count"]}
            for row in saved.values()
        ]
        return {"asked": past[::-1], "answers_left": answers_left(saved, settings)}

    @app.get("/questions")
    def questions():
        return {path.name: read_file(path) for path in sorted(QUESTIONS.glob("*.toml"))}

    if demo:
        @app.get("/demo/attack")
        def demo_attack():
            return demo

    @app.exception_handler(BadQuestion)
    def bad_question(request: Request, error: BadQuestion):
        return JSONResponse({"status": "invalid", "problems": error.problems}, 400)

    @app.exception_handler(RequestValidationError)
    def not_json(request: Request, error: RequestValidationError):
        # FastAPI's own reply repeats what was sent, so replace it.
        return JSONResponse({"status": "invalid", "problems": ["Send one question as a JSON object."]}, 400)

    @app.exception_handler(Stop)
    def stopped(request: Request, error: Stop):
        return JSONResponse({"status": "stopped", "message": str(error)}, 409)

    @app.exception_handler(Exception)
    def unexpected(request: Request, error: Exception):
        # The error's own text can quote a raw value, so it never leaves.
        return JSONResponse({"status": "error"}, 500)

    return app
