"""The clean store's tables, and the two helpers that open a store and make a table."""

import json
from pathlib import Path

import duckdb

from tenfence.settings import Settings, Stop

STORE_FILE = "clean.duckdb"

TABLES = {
    "patients": """
        patient_id TEXT, name_id TEXT, address_id TEXT, ssn_id TEXT, drivers_id TEXT,
        passport_id TEXT, sex TEXT, race TEXT, ethnicity TEXT, marital TEXT, death_date DATE""",
    "conditions": """
        patient_id TEXT, encounter_id TEXT, code TEXT, start_date DATE, stop_date DATE,
        age_at_start INTEGER""",
    "medications": """
        patient_id TEXT, encounter_id TEXT, payer_id TEXT, code TEXT, generics TEXT[],
        start_date DATE, stop_date DATE, age_at_start INTEGER,
        reason_code TEXT""",
    "observations": """
        patient_id TEXT, encounter_id TEXT, code TEXT, date DATE, age INTEGER, value DOUBLE,
        unit TEXT, text_value TEXT""",
    "build_info": "dataset_id TEXT, dates_shifted BOOLEAN, min_count INTEGER",
}


def create_tables(con: duckdb.DuckDBPyConnection, schema: str = "main") -> None:
    """Create the empty tables in one schema, "main" for the store or "truth" in memory."""
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    for name, columns in TABLES.items():
        con.execute(f"CREATE TABLE {schema}.{name} ({columns})")


def open_store(folder: Path, settings: Settings) -> duckdb.DuckDBPyConnection:
    """Open a built store for reading only."""
    path = folder / STORE_FILE
    if not path.is_file():
        raise Stop(f"There is no store in {folder}. Run `tenfence run --data PATH` first.")
    con = duckdb.connect(path, read_only=True)
    built_with = con.execute("SELECT min_count FROM build_info").fetchone()[0]
    if built_with != settings.min_count:
        con.close()
        raise Stop("min_count changed after the store was built. Run `tenfence run` again.")
    return con


def make_table(con, name: str, columns: dict[str, str], rows: list[tuple]) -> None:
    """Make a table from Python rows.

    The rows travel as one JSON text, because DuckDB takes 13 seconds to convert 40,000 of them
    one value at a time.
    """
    shape = json.dumps([columns])
    con.execute(f"CREATE TABLE {name} AS SELECT item.* FROM "
                f"(SELECT unnest(from_json($rows, '{shape}')) AS item)",
                {"rows": json.dumps([dict(zip(columns, row, strict=True)) for row in rows])})
