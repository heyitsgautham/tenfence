"""What several test files share."""

from dataclasses import replace
from datetime import date

import duckdb
import pytest
from edge_people import edge_people

from tenfence.build import build
from tenfence.settings import QUESTIONS, Settings, load_settings
from tenfence.question import read_file
from tenfence.store import STORE_FILE, create_tables

AS_OF = date(2026, 12, 27)  # fixed, so the tests give the same result on any day


@pytest.fixture(scope="session")
def settings() -> Settings:
    """The shipped limits, 10, 15 and 40, with no waiting before a reply."""
    return replace(load_settings(), min_reply_seconds=0)


@pytest.fixture
def research_question() -> dict:
    """The brief's question as raw data, new for each test so a test may change it."""
    return read_file(QUESTIONS / "metformin.toml")


@pytest.fixture
def tiny_store(tmp_path, settings):
    """An empty store that a test fills with its own rows, open for writing."""
    with duckdb.connect(tmp_path / STORE_FILE) as con:
        create_tables(con)
        con.execute("INSERT INTO build_info VALUES ('test', true, ?)", [settings.min_count])
        yield con


@pytest.fixture(scope="session")
def edge_folder(tmp_path_factory):
    """The raw files of the 26 edge people."""
    folder = tmp_path_factory.mktemp("edge")
    edge_people(folder)
    return folder


@pytest.fixture(scope="session")
def edge_store(edge_folder, tmp_path_factory, settings):
    """The folder of the store built from the edge people. Its key is in ../key."""
    out = tmp_path_factory.mktemp("edge_store") / "out"
    build(edge_folder, out, out.parent / "key", AS_OF, True, settings)
    return out
