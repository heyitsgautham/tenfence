"""Reading the raw files."""

import csv

import duckdb
import fsspec
import pytest

from tenfence.load import LAYOUT, load
from tenfence.settings import Stop

PATIENT = {"Id": "p1", "BIRTHDATE": "1980-05-01", "SSN": "999-11-2222", "FIRST": "Ann", "LAST": "Smith"}


def write_raw(folder, **rows):
    """Write the four files. Each row is a dict, and columns it leaves out stay blank."""
    for file, columns in LAYOUT.items():
        with open(folder / f"{file}.csv", "w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, columns, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows.get(file, []))
    return folder


def load_conditions(folder, content: bytes):
    """Load a folder whose conditions.csv has exactly this content."""
    write_raw(folder, patients=[PATIENT])
    (folder / "conditions.csv").write_bytes(content)
    con = duckdb.connect()
    return con, load(con, folder)["conditions"]


HEADER = b"START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION\n"
ROW = b"2015-03-10,,p1,e1,44054006,Diabetes\n"


def test_headers_match_in_any_order_and_spelling(tmp_path):
    content = (b"\xef\xbb\xbf code ,New,description,Stop,START,patient,Encounter\r\n"
               b"44054006,x,Diabetes,, 2015-03-10\t,P1,e1\r\n")
    con, count = load_conditions(tmp_path, content)
    assert (count.rows, count.unreadable, count.extra_columns) == (1, [], 1)
    row = con.execute("SELECT row, START, STOP, PATIENT, CODE FROM raw_conditions").fetchall()
    assert row == [(1, "2015-03-10", None, "P1", "44054006")]


@pytest.mark.parametrize("content, message", [
    (b"", "conditions.csv is empty"),
    (b"START,STOP,PATIENT,ENCOUNTER,DESCRIPTION\n", "conditions.csv has no column CODE"),
    (b"\n" + HEADER + ROW, "conditions.csv has no column START"),
    (b"code," + HEADER + b"1," + ROW, "two columns with the same name"),
    (HEADER + ROW + b'2015-03-10,,"p1"x,e1,1,Secret\n' + ROW, "broken quote on line 3"),
    (HEADER + ROW + b'2015-03-10,,"p1,e1,1,Secret\n' + ROW, "broken quote on line 3"),
    (HEADER + ROW.replace(b"\n", b"\r") + ROW, "Check how its lines end"),
])
def test_a_file_we_cannot_trust_stops_the_run(content, message, tmp_path):
    with pytest.raises(Stop, match=message) as stopped:
        load_conditions(tmp_path, content)
    assert "Secret" not in str(stopped.value)


def test_a_missing_file_stops_the_run(tmp_path):
    (write_raw(tmp_path) / "medications.csv").unlink()
    with pytest.raises(Stop, match="medications.csv is missing"):
        load(duckdb.connect(), tmp_path)


def test_a_header_with_no_rows_is_fine(tmp_path):
    counts = load(duckdb.connect(), write_raw(tmp_path))
    assert all((count.rows, count.unreadable) == (0, []) for count in counts.values())


def test_bad_lines_keep_their_real_line_numbers(tmp_path):
    content = (HEADER                                                       # line 1
               + b'2015-03-10,,p1,e1,44054006,"two\nlines"\n'               # lines 2 and 3
               + b"\n"                                                      # line 4 is empty
               + b"2015-03-10,,p1\n"                                        # line 5 is short
               + ROW                                                        # line 6
               + b"2015-03-10,,p1,e1,44054006,Diabetes,and,more\n"          # line 7 is long
               + b"2015-03-10,,p1,e1,44054006,Diab\xff\xffetes\n"           # line 8 is bad UTF-8
               + ROW)                                                       # line 9
    con, count = load_conditions(tmp_path, content)
    assert (count.rows, count.unreadable) == (3, [5, 7, 8])
    assert con.execute("SELECT row FROM raw_conditions").fetchall() == [(1,), (2,), (3,)]


def test_a_file_that_mixes_line_endings_loads(tmp_path):
    # Python's csv.writer ends lines like Windows, so a row added that way mixes the two kinds.
    content = HEADER + ROW + ROW.replace(b"\n", b"\r\n") + b"short\n" + ROW
    con, count = load_conditions(tmp_path, content)
    assert (count.rows, count.unreadable) == (3, [4])
    assert con.execute("SELECT DISTINCT DESCRIPTION FROM raw_conditions").fetchall() == [("Diabetes",)]
    assert fsspec.filesystem("memory").find("/") == []  # the copy is gone
    with pytest.raises(Stop, match="broken quote on line 5"):
        load_conditions(tmp_path, content[:-len(ROW)] + b'2015-03-10,,"p1"x,e1,1,a\r\n')


def test_broken_characters_in_an_extra_column(tmp_path):
    content = HEADER.replace(b"\n", b",NOTE\n") + ROW.replace(b"\n", b",\xff\n")
    _, count = load_conditions(tmp_path, content)
    assert (count.rows, count.unreadable) == (0, [2])


def test_the_word_null_stays_in_a_name(tmp_path):
    folder = write_raw(tmp_path, patients=[PATIENT | {"LAST": "Null", "RACE": "null"}], observations=[
        {"VALUE": "null", "UNITS": " NULL ", "DESCRIPTION": "null", "TYPE": "\u2003\u00a0text "}])
    con = duckdb.connect()
    load(con, folder)
    row = con.execute("SELECT VALUE, UNITS, DESCRIPTION, TYPE FROM raw_observations").fetchone()
    assert row == (None, None, "null", "text")
    assert con.execute("SELECT LAST, RACE FROM raw_patients").fetchone() == ("Null", None)


def test_raw_rows_never_spill_to_disk(tmp_path):
    con = duckdb.connect()
    load(con, write_raw(tmp_path))
    assert con.execute("SELECT current_setting('temp_directory')").fetchone()[0] == ""
    # DuckDB keeps whole raw lines in reject_errors, so it must be gone.
    names = {name for (name,) in con.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
    assert names == {f"text_{file}" for file in LAYOUT}
