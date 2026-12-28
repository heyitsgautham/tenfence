"""The web page and its routes."""

from math import ceil
from pathlib import Path
from threading import Lock
from time import monotonic, sleep

from fastapi import Body, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from tenfence.ledger import answers_left, ask, open_ledger, parse_saved, saved_questions, store_info
from tenfence.question import BadQuestion, english, lists, read_file
from tenfence.settings import PACKAGE, QUESTIONS, Settings, Stop

MAX_BODY = 64 * 1024  # bytes, far more than any real question needs


def invalid(problem: str, code: int) -> JSONResponse:
    return JSONResponse({"status": "invalid", "problems": [problem]}, code)


def wait_for_step(started: float, step: float) -> None:
    """Sleep until a whole number of steps has passed since the start.

    Rule 3 of the guard stops early for some refusals, and an even time hides which ones.
    """
    if step:
        took = monotonic() - started
        sleep(max(1, ceil(took / step)) * step - took)


def make_app(
    con, study: str, ledger_path: Path, settings: Settings, demo: dict | None = None
) -> FastAPI:
    """Return the web app, which has /demo/attack only when demo holds the attack steps."""
    app = FastAPI(title="Tenfence")
    # One count at a time, waiting included. Otherwise a second request, or the list in /asked, could
    # show when the first count was really done.
    turn = Lock()
    # Refuse other host names, so a website can't point its own name at this computer and read counts.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.mount("/fonts", StaticFiles(directory=PACKAGE / "fonts"))

    @app.middleware("http")
    async def limit_size(request: Request, go_on):
        # A body without a stated length could go on for ever, so it counts as too long.
        length = request.headers.get("content-length", "")
        if request.method == "POST" and not (length.isdecimal() and int(length) <= MAX_BODY):
            return invalid("Send one question of 64 KB or less, and state its length.", 413)
        return await go_on(request)

    @app.get("/", include_in_schema=False)
    def page():
        return FileResponse(PACKAGE / "page.html")

    # These are plain functions and not async, so a slow count never freezes the page.
    # Another count waits for its turn.
    @app.post("/count")
    def count(question: dict = Body(examples=[read_file(QUESTIONS / "metformin.toml")])):
        with turn:
            started = monotonic()
            try:
                # A cursor per request, because one DuckDB connection is not safe across threads.
                with con.cursor() as cursor:
                    reply = vars(ask(question, cursor, study, ledger_path, settings)).copy()
            finally:  # errors wait too, and the ledger's lock is already free here
                wait_for_step(started, settings.min_reply_seconds)
        if reply["status"] == "answered":
            del reply["message"]
        return reply

    @app.get("/asked")
    def asked():
        """The questions this study already asked, newest first, for the page's list."""
        with turn, con.cursor() as cursor:
            dataset_id, _ = store_info(cursor)
            with open_ledger(ledger_path) as db:
                saved = saved_questions(db, study, dataset_id)
        # A calendar question may be older than a rebuild with shifted dates. Nothing is counted
        # here, so read it as if dates were not shifted.
        past = [
            {"question": english(parse_saved(row, dates_shifted=False)),
             "status": row["status"], "count": row["count"]}
            for row in saved.values()
        ]
        return {"asked": past[::-1], "answers_left": answers_left(saved, settings)}

    @app.get("/lists")
    def names():
        """The names the page's second form offers, and whether calendar dates can be asked about."""
        with con.cursor() as cursor:
            return {**lists(), "calendar": not store_info(cursor)[1]}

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
        return invalid("Send one question as a JSON object.", 400)

    @app.exception_handler(HTTPException)
    def web_error(request: Request, error: HTTPException):
        if error.status_code == 400:  # a body that isn't even text, or is nested too deep to read
            return not_json(request, error)
        return JSONResponse({"status": "error"}, error.status_code)  # such as an unknown address

    @app.exception_handler(Stop)
    def stopped(request: Request, error: Stop):
        return JSONResponse({"status": "stopped", "message": str(error)}, 409)

    @app.exception_handler(Exception)
    def unexpected(request: Request, error: Exception):
        # The error's own text can quote a raw value, so it never leaves.
        return JSONResponse({"status": "error"}, 500)

    return app
