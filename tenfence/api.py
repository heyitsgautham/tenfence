"""The web page and its routes."""

from pathlib import Path

from fastapi import FastAPI

from tenfence.settings import Settings


def make_app(
    con, study: str, ledger_path: Path, settings: Settings, demo: dict | None = None
) -> FastAPI:
    """Return the web app, which has /demo/attack only when demo holds the attack steps."""
    raise NotImplementedError
