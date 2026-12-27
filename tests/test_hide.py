"""Made-up IDs, ages, date shift and the leak scan."""

import csv
import os
import time
from datetime import date

import duckdb
import pytest
from test_clean import CONDITION, DRUG, RESULT, cleaned
from test_load import PATIENT

from tenfence.hide import PREFIXES, hide, made_up_id, read_key, shift_days
from tenfence.scan import ALLOWED, holds_any, scan
from tenfence.settings import Settings, Stop
from tenfence.store import STORE_FILE, TABLES, open_store

KEY = b"k" * 32


def hidden(folder, min_count=1, shift=True, **rows):
    """Build a store from a small raw folder, and return the raw connection and the store's path."""
    con, _ = cleaned(folder, **rows)
    path = folder / STORE_FILE
    hide(con, KEY, "0" * 64, shift, Settings(min_count, 15, 40), path)
    return con, path


def select(path, sql):
    with duckdb.connect(path, read_only=True) as store:
        return store.execute(sql).fetchall()


def test_ids_are_stable_and_keyed():
    made_up = made_up_id(KEY, "patient", "p1")
    assert made_up == made_up_id(KEY, "patient", "p1")
    assert made_up != made_up_id(b"x" * 32, "patient", "p1")
    ids = {made_up_id(KEY, kind, "p1") for kind in PREFIXES}
    assert len({one[2:] for one in ids}) == len(PREFIXES)  # differ in more than the prefix
    assert all(len(one) == 18 for one in ids)
    # A store with true dates can't be joined to the shifted one.
    assert made_up_id(KEY, "patient", "p1", shift=False) not in ids


def test_the_key_is_made_once_and_stays_private(tmp_path):
    path = tmp_path / "new" / "key"
    key = read_key(path)
    assert len(key) == 32 and read_key(path) == key
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    path.write_text("broken")
    with pytest.raises(Stop, match="damaged"):
        read_key(path)
    assert path.read_text() == "broken"


def test_people_who_share_an_ssn_and_address_are_not_linked(tmp_path):
    shared = PATIENT | {"ADDRESS": "1 Oak Street", "DRIVERS": "S99912345"}
    _, path = hidden(tmp_path, patients=[shared, shared | {"Id": "p2", "DRIVERS": ""}])
    rows = select(path, "SELECT name_id, address_id, ssn_id, drivers_id, passport_id FROM patients")
    for one, two in list(zip(*rows))[:3]:
        assert one and two and one != two
    assert sum(row[3] is None for row in rows) == 1  # a blank licence stays blank
    assert all(row[4] is None for row in rows)


@pytest.mark.parametrize("birth, day, age", [
    ("2000-02-29", "2018-02-28", 17),
    ("2000-02-29", "2018-03-01", 18),
    ("2000-03-01", "2018-03-01", 18),
    ("1900-01-01", "2015-01-01", 90),
    ("", "2015-01-01", None),
    ("1980-05-01", "", None),
])
def test_ages_come_from_true_dates(birth, day, age, tmp_path):
    _, path = hidden(tmp_path, patients=[PATIENT | {"BIRTHDATE": birth}],
                     conditions=[CONDITION | {"START": day}])
    assert select(path, "SELECT age_at_start FROM conditions") == [(age,)]


def test_one_patient_has_one_shift_in_all_files(tmp_path):
    rows = {"patients": [PATIENT | {"DEATHDATE": "2020-01-01"}],
            "conditions": [CONDITION | {"STOP": "2015-03-12"}],
            "medications": [DRUG | {"STOP": "2015-04-10"}],
            "observations": [RESULT]}
    dates = """SELECT death_date, c.start_date, c.stop_date, m.start_date, o.date, m.stop_date
               FROM patients, conditions c, medications m, observations o"""
    true = (date(2020, 1, 1), date(2015, 3, 10), date(2015, 3, 12), date(2015, 3, 10),
            date(2015, 6, 1), date(2015, 4, 10))
    con, path = hidden(tmp_path, **rows)
    [shifted] = select(path, dates)
    assert {(old - new).days for old, new in zip(true, shifted)} == {shift_days(KEY, "p1")}
    assert 1 <= shift_days(KEY, "p1") <= 365

    (tmp_path / "plain").mkdir()
    shifted_id = select(path, "SELECT patient_id FROM patients")
    _, path = hidden(tmp_path / "plain", shift=False, **rows)
    assert select(path, "SELECT patient_id FROM patients") != shifted_id
    assert select(path, dates) == [true]
    assert select(path, "SELECT dates_shifted FROM build_info") == [(False,)]


def test_small_groups_become_other_or_blank(tmp_path):
    def people(first, count, **fields):
        return [PATIENT | {"Id": f"p{first + number}"} | fields for number in range(count)]

    _, path = hidden(tmp_path, min_count=3, patients=[
        *people(0, 3, RACE="White", GENDER="f"),
        *people(10, 2, RACE="Native", GENDER="x"),
        *people(20, 1, RACE="Ann Smith", GENDER="M")])
    assert select(path, "SELECT race, count(*) FROM patients GROUP BY ALL ORDER BY ALL") == [
        ("other", 3), ("white", 3)]
    assert select(path, "SELECT sex, count(*) FROM patients GROUP BY ALL ORDER BY ALL") == [
        ("F", 3), ("M", 1), (None, 2)]


def test_a_name_typed_as_race_never_stays(tmp_path):
    people = [PATIENT | {"Id": f"p{number}", "RACE": "Ann Smith", "ETHNICITY": "Ann Smith"} for number in range(12)]
    _, path = hidden(tmp_path, min_count=10, patients=people)
    assert select(path, "SELECT DISTINCT race, ethnicity FROM patients") == [("other",) * 2]


def test_every_column_reaches_the_store(tmp_path):
    con, path = hidden(tmp_path, shift=False,
        patients=[PATIENT | {"ADDRESS": "a", "DRIVERS": "d", "PASSPORT": "t", "GENDER": "F", "RACE": "white",
                             "ETHNICITY": "hispanic", "DEATHDATE": "2020-01-01"}],
        conditions=[CONDITION | {"STOP": "2015-03-12"}],
        medications=[DRUG | {"ENCOUNTER": "e1", "STOP": "2015-04-10"}],
        observations=[RESULT | {"ENCOUNTER": "e2"}])
    patient, name, address, ssn, drivers, passport, first, second = (
        made_up_id(KEY, kind, raw, shift=False) for kind, raw in [
            *((kind, "p1") for kind in ("patient", "name", "address", "ssn", "drivers", "passport")),
            ("encounter", "e1"), ("encounter", "e2")])
    assert select(path, "FROM patients") == [
        (patient, name, address, ssn, drivers, passport, "F", "white", "hispanic", date(2020, 1, 1))]
    assert select(path, "FROM conditions") == [
        (patient, first, "44054006", date(2015, 3, 10), date(2015, 3, 12), 34)]
    assert select(path, "FROM medications") == [
        (patient, first, "860975", ["metformin"], date(2015, 3, 10), date(2015, 4, 10), 34)]
    assert select(path, "FROM observations") == [
        (patient, second, "4548-4", date(2015, 6, 1), 35, 6.5, "%", None)]
    assert scan(con, path, []) == []


def test_the_store_is_in_made_up_order(tmp_path):
    people = [PATIENT | {"Id": f"p{number}"} for number in range(50)]
    ids = [{"PATIENT": person["Id"]} for person in people]
    _, path = hidden(tmp_path, patients=people, conditions=[CONDITION | one for one in ids],
                     medications=[DRUG | one for one in ids], observations=[RESULT | one for one in ids])
    raw_order = [made_up_id(KEY, "patient", person["Id"]) for person in people]
    for table in ("patients", "conditions", "medications", "observations"):
        stored = [one for (one,) in select(path, f"SELECT patient_id FROM {table}")]
        assert stored == sorted(raw_order) != raw_order


def test_the_row_log_holds_no_made_up_id(edge_store):
    with open(edge_store / "row_log.csv", encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert rows
    assert list(rows[0]) == ["file", "position", "position_kind", "action", "rule", "column", "kept_position"]
    words = {word for row in rows for word in row.values()}
    with open_store(edge_store, Settings(10, 15, 40)) as con:
        ids = con.execute("SELECT unnest([patient_id, name_id, ssn_id]) FROM patients").fetchall()
    assert ids and not words & {one for (one,) in ids}


# Leak scan.

ADDRESS = PATIENT | {"ADDRESS": "1 Oak Street", "MAIDEN": "Jones", "LAT": "42.123456",
                     "PASSPORT": "X7654321X"}


def test_a_clean_store_passes(tmp_path):
    con, path = hidden(tmp_path, patients=[ADDRESS], conditions=[CONDITION], observations=[RESULT])
    assert scan(con, path, []) == []


@pytest.mark.parametrize("table, column, planted", [
    ("patients", "address_id", "1 OAK Street"),
    ("patients", "name_id", "Jones"),
    ("patients", "race", "1980-05-01"),
    ("conditions", "encounter_id", "e1"),
    ("conditions", "code", "999112222"),
    ("medications", "generics", ["metformin", "Ann"]),
    ("medications", "code", "7654321"),
    ("observations", "code", "765432-1"),
    ("observations", "unit", "42.123456"),
    ("observations", "code", "Smith, Ann"),
    ("observations", "text_value", "Smith by trade"),
])
def test_the_scan_finds_a_planted_value(table, column, planted, tmp_path):
    con, path = hidden(tmp_path, patients=[ADDRESS], conditions=[CONDITION], medications=[DRUG],
                       observations=[RESULT])
    with duckdb.connect(path) as store:
        store.execute(f"UPDATE {table} SET {column} = ?", [planted])
    assert scan(con, path, []) == [f"{table}.{column}"]


@pytest.mark.parametrize("leak", [
    "Ann SMITH", "smith, ann", "999-11-2222", "999112222", "S9991234", "S999-1234", "X12345678X",
    "1 oak street", "1980-05-01", "42.123456", "-71.123456", "1234.56", "patient-1", "stranger-1",
    "encounter-1", "encounter-2", "encounter-3", "payer-1"])
def test_the_scan_finds_every_kind_of_identifier_in_a_text_file(leak, tmp_path):
    person = ADDRESS | {"Id": "patient-1", "DRIVERS": "S999-1234", "PASSPORT": "X12345678X",
                        "LON": "-71.123456", "HEALTHCARE_EXPENSES": "1234.56"}
    con, path = hidden(tmp_path, patients=[person], conditions=[CONDITION | {"ENCOUNTER": "encounter-1"}],
                       medications=[DRUG | {"ENCOUNTER": "encounter-2", "PAYER": "payer-1"}],
                       observations=[RESULT | {"ENCOUNTER": "encounter-3", "PATIENT": "stranger-1"}])
    bad = tmp_path / "bad.csv"
    bad.write_text(f"file,position\npatients,{leak}\n")
    assert scan(con, path, [bad]) == ["bad.csv"]


def test_the_scan_is_quick_on_a_long_log(tmp_path):
    # A run that rejects most rows writes a long log, and many IDs start like a row number.
    log = tmp_path / "row_log.csv"
    log.write_text("".join(f"observations,{row},row,rejected,date_in_future,DATE,\n" for row in range(300_000)))
    names = {f"{number}a-4000-8000-0000{number}" for number in range(100_000, 130_000)}
    start = time.perf_counter()
    assert not holds_any(log, names)
    assert time.perf_counter() - start < 15
    assert holds_any(log, names | {"s,299999,r"})


def test_an_ordinary_word_as_a_surname_does_not_stop_a_good_run(tmp_path):
    con, path = hidden(tmp_path, patients=[PATIENT | {"LAST": "Spelling", "MAIDEN": "Stroke"}])
    report = tmp_path / "report.md"
    report.write_text("another spelling, such as stroke")
    assert scan(con, path, [report]) == []


def test_the_scan_finds_a_new_column(tmp_path):
    con, path = hidden(tmp_path)
    with duckdb.connect(path) as store:
        store.execute("ALTER TABLE patients ADD COLUMN city TEXT")
    assert scan(con, path, []) == ["patients.city, which is not an allowed column"]


def test_the_allowed_columns_are_the_columns_of_the_store():
    with duckdb.connect() as con:
        for table, columns in TABLES.items():
            con.execute(f"CREATE TABLE {table} ({columns})")
            names = [row[0] for row in con.execute(f"DESCRIBE {table}").fetchall()]
            assert names == list(ALLOWED[table])
