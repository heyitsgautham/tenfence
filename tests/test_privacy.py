"""What the finished store must never give away, checked from the raw files to the store."""

from datetime import date

import duckdb
import pytest
from conftest import AS_OF

from tenfence.build import build
from tenfence.clean import clean
from tenfence.load import load
from tenfence.madeup import (
    DIABETES, HBA1C, METFORMIN, add_condition, add_drug, add_patient, add_result, no_files,
    random_people, raw_id, write,
)
from tenfence.scan import scan
from tenfence.store import STORE_FILE, open_store


def test_every_date_of_a_patient_moves_by_the_same_days(tmp_path, settings):
    files = no_files()
    patient = add_patient(files, 1, "1975-01-01", death="2020-01-05")
    add_condition(files, patient, DIABETES, "2014-02-01")
    files["conditions"][0]["STOP"] = "2014-05-06"
    add_drug(files, patient, METFORMIN, "2015-03-10")
    files["medications"][0]["STOP"] = "2015-09-10T08:00:00Z"
    add_result(files, patient, HBA1C, "2016-06-01", "6.5", "%")
    write(tmp_path, files)
    build(tmp_path, tmp_path / "out", tmp_path / "key", AS_OF, True, settings)
    true = [date(2020, 1, 5), date(2014, 2, 1), date(2014, 5, 6), date(2015, 3, 10),
            date(2015, 9, 10), date(2016, 6, 1)]
    with open_store(tmp_path / "out", settings) as con:
        [stored] = con.execute("""
            SELECT death_date, c.start_date, c.stop_date, m.start_date, m.stop_date, o.date
            FROM patients, conditions c, medications m, observations o""").fetchall()
    [days] = {(old - new).days for old, new in zip(true, stored)}
    assert 1 <= days <= 365


@pytest.mark.parametrize("table, columns", [
    ("patients", "patient_id"),
    ("conditions", "patient_id, start_date, code"),
    ("medications", "patient_id, start_date, code"),
    ("observations", "patient_id, date, code"),
])
def test_every_table_is_in_made_up_id_order(table, columns, messy_store, settings):
    with open_store(messy_store, settings) as con:
        stored = con.execute(f"SELECT {columns} FROM {table}").fetchall()
        in_order = con.execute(f"SELECT {columns} FROM {table} ORDER BY {columns}").fetchall()
    assert len({row[0] for row in stored}) > 10
    # A blank date may come first or last, so compare the IDs, then only the rows with every value.
    assert [row[0] for row in stored] == [row[0] for row in in_order]
    full, full_in_order = ([row for row in rows if None not in row] for rows in (stored, in_order))
    assert full == full_in_order


@pytest.fixture(scope="module")
def messy_store(tmp_path_factory, settings):
    place = tmp_path_factory.mktemp("messy")
    random_people(place, 1, 60)
    build(place, place / "out", place / "key", AS_OF, True, settings)
    return place / "out"


# Every kind of raw value the scan must know, as (file, column).
SECRETS = [
    ("patients", "Id"), ("patients", "SSN"), ("patients", "DRIVERS"), ("patients", "PASSPORT"),
    ("patients", "ADDRESS"), ("patients", "LAT"), ("patients", "LON"),
    ("patients", "HEALTHCARE_EXPENSES"),
    ("conditions", "ENCOUNTER"), ("medications", "ENCOUNTER"), ("medications", "PAYER"),
    ("observations", "ENCOUNTER"),
    # The last row of each of these files belongs to a patient whom patients.csv doesn't have.
    ("conditions", "PATIENT"), ("medications", "PATIENT"), ("observations", "PATIENT"),
]


@pytest.fixture(scope="module")
def raw(tmp_path_factory, settings):
    """The raw rows of one known patient and three unknown ones, their folder and their store."""
    place = tmp_path_factory.mktemp("raw")
    files = no_files()
    patient = add_patient(files, 1, "1975-01-01")
    for conditions, medications, observations in [
            (patient, patient, patient), (raw_id("fa1", 1), raw_id("fa2", 1), raw_id("fa3", 1))]:
        add_condition(files, conditions, DIABETES, "2014-01-01")
        add_drug(files, medications, METFORMIN, "2015-03-10")
        add_result(files, observations, HBA1C, "2015-06-01", "6.5", "%")
    write(place, files)
    build(place, place / "out", place / "key", AS_OF, True, settings)
    return files, place


def scan_report(place, report, text) -> list[str]:
    """Scan the good store together with a report that holds the text."""
    report.write_text(text, encoding="utf-8")
    with duckdb.connect() as con:
        load(con, place)
        clean(con, AS_OF)
        return scan(con, place / "out" / STORE_FILE, [report])


def test_the_scan_passes_a_good_store_and_report(raw, tmp_path):
    assert scan_report(raw[1], tmp_path / "report.md", "Nothing here.") == []


@pytest.mark.parametrize("file, column", SECRETS)
def test_the_scan_knows_every_kind_of_raw_value(file, column, raw, tmp_path):
    files, place = raw
    text = f"One row held {files[file][-1][column]} by mistake."
    assert scan_report(place, tmp_path / "report.md", text) == ["report.md"]


def test_the_scan_knows_full_names(raw, tmp_path):
    text = "One row held Firstname1 Lastname1 by mistake."
    assert scan_report(raw[1], tmp_path / "report.md", text) == ["report.md"]
