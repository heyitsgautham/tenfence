"""Searches everything we publish for raw identifiers."""

from pathlib import Path

# A new column can't reach the store until someone adds it here.
ALLOWED = {
    "patients": "patient_id name_id address_id ssn_id drivers_id passport_id sex race ethnicity "
                "marital death_date",
    "conditions": "patient_id encounter_id code start_date stop_date age_at_start",
    "medications": "patient_id encounter_id payer_id code generics start_date stop_date "
                   "age_at_start dispenses reason_code",
    "observations": "patient_id encounter_id code date age value unit text_value",
    "codes": "system code name",
    "build_info": "dataset_id dates_shifted min_count",
}
# Short closed lists, where a surname such as Black would match by chance.
CLOSED_LISTS = {"sex", "race", "ethnicity", "marital"}


def scan(con, store_path: Path, text_files: list[Path]) -> list[str]:
    """Return the places that hold a raw identifier, so an empty list is good.

    It reads cells and not the file's bytes, because DuckDB compresses text.
    """
    collect_identifiers(con)
    con.execute("ATTACH '{}' AS store (READ_ONLY)".format(str(store_path).replace("'", "''")))
    places = scan_store(con)
    con.execute("DETACH store")
    identifiers = [text for (text,) in con.execute("SELECT DISTINCT text FROM identifiers").fetchall()]
    return places + [path.name for path in text_files if holds_any(path, identifiers)]


def collect_identifiers(con) -> None:
    """Make the table identifiers from the raw rows, including the rows we rejected."""
    con.execute("""
        CREATE TABLE identifiers AS SELECT DISTINCT kind, lower(text) AS text FROM (
            SELECT unnest([
                {kind: 'id', text: Id}, {kind: 'ssn', text: SSN}, {kind: 'drivers', text: DRIVERS},
                {kind: 'passport', text: PASSPORT}, {kind: 'address', text: ADDRESS},
                {kind: 'full name', text: FIRST || ' ' || LAST}, {kind: 'surname', text: LAST},
                {kind: 'maiden name', text: MAIDEN}, {kind: 'place', text: LAT},
                {kind: 'place', text: LON}, {kind: 'expenses', text: HEALTHCARE_EXPENSES}
            ], recursive := true) FROM raw_patients
            UNION ALL SELECT 'id', PATIENT FROM raw_conditions
            UNION ALL SELECT 'id', PATIENT FROM raw_medications
            UNION ALL SELECT 'id', PATIENT FROM raw_observations
            UNION ALL SELECT 'id', ENCOUNTER FROM raw_conditions
            UNION ALL SELECT 'id', ENCOUNTER FROM raw_medications
            UNION ALL SELECT 'id', ENCOUNTER FROM raw_observations
            UNION ALL SELECT 'id', PAYER FROM raw_medications)
        -- A short plain number can equal a lab code or a row position by chance.
        WHERE text IS NOT NULL AND NOT regexp_full_match(text, '[0-9]{1,8}')""")


def scan_store(con) -> list[str]:
    places = []
    columns = con.execute("SELECT table_name, column_name, data_type FROM duckdb_columns() "
                          "WHERE database_name = 'store'").fetchall()
    for table, column, kind in columns:
        place = f"{table}.{column}"
        if column not in ALLOWED.get(table, "").split():
            places.append(f"{place}, which is not an allowed column")
        if not kind.startswith("VARCHAR") or column in CLOSED_LISTS:
            continue
        cell = f"unnest({column})" if kind == "VARCHAR[]" else column
        match = "cell = text"
        if column == "text_value":
            # Skip lone surnames inside a longer text, because a surname can be an ordinary word.
            match += (" OR kind IN ('ssn', 'drivers', 'passport', 'address', 'full name')"
                      " AND contains(cell, text)")
        if con.execute(f"""
                SELECT count(*) FROM (SELECT DISTINCT lower({cell}) AS cell FROM store.{table})
                JOIN identifiers ON {match}""").fetchone()[0]:
            places.append(place)
    return places


def holds_any(path: Path, identifiers: list[str]) -> bool:
    """Return whether a text file holds an identifier of 6 characters or more."""
    text = path.read_text("utf-8").lower()
    # Searching a big log for 100,000 identifiers is slow, so first drop the ones whose first 6
    # characters are nowhere in it.
    pieces = {text[start:start + 6] for start in range(len(text) - 5)}
    return any(name[:6] in pieces and name in text for name in identifiers if len(name) >= 6)
