"""Swaps identifiers for made-up IDs, works out ages, shifts dates and writes the store."""

import hmac
import os
import secrets
from pathlib import Path

from tenfence.load import make_table
from tenfence.settings import Settings, Stop, rule_rows
from tenfence.store import create_tables

PREFIXES = {"patient": "P", "name": "N", "address": "A", "ssn": "S", "drivers": "D",
            "passport": "T", "encounter": "E", "payer": "Y"}


def read_key(path: Path) -> bytes:
    """Read the secret key, or make and save a new one on first use."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        # O_EXCL never overwrites a key, and 0o600 lets only the owner read it.
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            file.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    try:
        key = bytes.fromhex(path.read_text())
    except ValueError:
        key = b""
    if len(key) != 32:
        raise Stop(f"{path} is damaged. Restore it, or delete it to start again with new made-up IDs.")
    return key


def made_up_id(key: bytes, kind: str, raw: str) -> str:
    """Return the made-up ID for one raw ID, such as P-1f2e... for kind "patient"."""
    code = hmac.new(key, f"{kind}|{raw}".encode(), "sha256").hexdigest()
    return f"{PREFIXES[kind]}-{code[:16]}"


def shift_days(key: bytes, patient: str) -> int:
    """Return how many days all dates of one patient move back, from 1 to 365."""
    code = hmac.new(key, f"shift|{patient}".encode(), "sha256").digest()
    return 1 + int.from_bytes(code) % 365


def hide(
    con, key: bytes, dataset_id: str, shift: bool, settings: Settings, store_path: Path
) -> None:
    """Make schema "truth" in memory, with made-up IDs and true dates, and write the store."""
    # Ages come from true dates, before any shift. 29 February turns a year older on 1 March.
    # least() skips blanks, so without the test for them a blank birth date would give 90.
    con.execute("""
        CREATE MACRO age_on(birth, day) AS CASE WHEN birth IS NOT NULL AND day IS NOT NULL THEN
            least(90, year(day) - year(birth)
                - CASE WHEN (month(day), day(day)) < (month(birth), day(birth)) THEN 1 ELSE 0 END)
            END""")
    make_ids(con, key)
    create_tables(con, "truth")
    fill_truth(con)
    for column in ("race", "ethnicity", "marital"):
        merge_rare(con, column, settings.min_count)
    write_store(con, dataset_id, shift, settings, store_path)


def make_ids(con, key: bytes) -> None:
    """Make hidden_patients, hidden_encounters and hidden_payers, which map raw IDs to made-up ones."""
    patients = [raw for (raw,) in con.execute("SELECT patient FROM clean_patients").fetchall()]
    # Every ID of a patient hashes the patient's raw ID, so nobody can test a guessed SSN.
    kinds = ("patient", "name", "address", "ssn", "drivers", "passport")
    make_table(con, "hidden_patients",
               {"raw": "TEXT", **{f"{kind}_id": "TEXT" for kind in kinds}, "days": "INTEGER"},
               [(raw, *(made_up_id(key, kind, raw) for kind in kinds), shift_days(key, raw))
                for raw in patients])
    encounters = con.execute("""
        SELECT encounter FROM clean_conditions UNION SELECT encounter FROM clean_medications
        UNION SELECT encounter FROM clean_observations""").fetchall()
    payers = con.execute("SELECT DISTINCT payer FROM clean_medications").fetchall()
    for kind, found in (("encounter", encounters), ("payer", payers)):
        make_table(con, f"hidden_{kind}s", {"raw": "TEXT", f"{kind}_id": "TEXT"},
                   [(raw, made_up_id(key, kind, raw)) for (raw,) in found if raw is not None])
    for kind in PREFIXES:
        table = f"hidden_{kind}s" if kind in ("encounter", "payer") else "hidden_patients"
        rows, ids = con.execute(f"SELECT count(*), count(DISTINCT {kind}_id) FROM {table}").fetchone()
        if rows != ids:
            raise Stop(f"Two {kind} records got the same made-up ID. Delete the key and run again.")


def fill_truth(con) -> None:
    """Copy the clean rows to schema truth with made-up IDs and ages, and without the raw values."""
    con.execute("""
        INSERT INTO truth.patients
        SELECT patient_id, CASE WHEN has_name THEN name_id END,
               CASE WHEN has_address THEN address_id END, CASE WHEN has_ssn THEN ssn_id END,
               CASE WHEN has_drivers THEN drivers_id END, CASE WHEN has_passport THEN passport_id END,
               CASE WHEN upper(sex) IN ('F', 'M') THEN upper(sex) END,
               lower(race), lower(ethnicity), lower(marital), death
        FROM clean_patients JOIN hidden_patients h ON h.raw = patient;

        INSERT INTO truth.conditions
        SELECT patient_id, encounter_id, code, day, stop_day, age_on(birth, day)
        FROM clean_conditions JOIN hidden_patients h ON h.raw = patient
        LEFT JOIN hidden_encounters e ON e.raw = encounter;

        INSERT INTO truth.medications
        SELECT patient_id, encounter_id, payer_id, code, generics, day, stop_day, age_on(birth, day),
               dispenses, reason_code
        FROM clean_medications JOIN hidden_patients h ON h.raw = patient
        LEFT JOIN hidden_encounters e ON e.raw = encounter
        LEFT JOIN hidden_payers y ON y.raw = payer;

        INSERT INTO truth.observations
        SELECT patient_id, encounter_id, code, day, age_on(birth, day), number, unit, text_value
        FROM clean_observations JOIN hidden_patients h ON h.raw = patient
        LEFT JOIN hidden_encounters e ON e.raw = encounter""")


def merge_rare(con, column: str, min_count: int) -> None:
    """Turn values that too few patients share into "other", and blank "other" if it stays small."""
    rare = f"SELECT {column} FROM truth.patients GROUP BY {column} HAVING count(*) < {min_count}"
    con.execute(f"UPDATE truth.patients SET {column} = 'other' WHERE {column} IN ({rare})")
    con.execute(f"UPDATE truth.patients SET {column} = NULL "
                f"WHERE {column} = 'other' AND 'other' IN ({rare})")


def write_store(con, dataset_id: str, shift: bool, settings: Settings, path: Path) -> None:
    """Write a new file with shifted dates, in made-up ID order so row order tells nothing."""
    con.execute("ATTACH '{}' AS store".format(str(path).replace("'", "''")))
    create_tables(con, "store.main")
    days = "days" if shift else "0"
    for table, dates, order in (
        ("patients", ["death_date"], "patient_id"),
        ("conditions", ["start_date", "stop_date"], "patient_id, start_date, code"),
        ("medications", ["start_date", "stop_date"], "patient_id, start_date, code"),
        ("observations", ["date"], "patient_id, date, code"),
    ):
        shifted = ", ".join(f"{date} - {days} AS {date}" for date in dates)
        con.execute(f"""
            INSERT INTO store.{table} SELECT t.* REPLACE ({shifted})
            FROM truth.{table} t JOIN hidden_patients USING (patient_id) ORDER BY {order}""")
    names = {("diagnosis", row["code"], row["name"]) for row in rule_rows("diagnoses.csv")}
    names |= {("lab", row["code"], row["name"]) for row in rule_rows("units.csv")}
    names |= {("drug", name, name) for row in rule_rows("drugs.csv")
              for name in row["generic"].split("|")}
    make_table(con, "names", {"system": "TEXT", "code": "TEXT", "name": "TEXT"}, sorted(names))
    con.execute("INSERT INTO store.codes FROM names")
    con.execute("INSERT INTO store.build_info VALUES (?, ?, ?)",
                [dataset_id, shift, settings.min_count])
    con.execute("DETACH store")
