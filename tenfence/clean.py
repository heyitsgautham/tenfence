"""The ordered cleaning rules for each file, and the log of every row they touch.

To add a rule, add one entry to RULES.
Rules that reject or remove a row run in the order listed, and the first one that fits wins.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from tenfence.load import LAYOUT, make_table
from tenfence.settings import Settings, Stop, rule_rows


@dataclass(frozen=True)
class Rule:
    """One cleaning rule. The action is rejected, removed, repaired or withheld."""

    name: str
    action: str
    column: str  # the source column, or blank when the rule is about the whole row
    when: str  # SQL that is true for a row the rule touches
    why: str


REPEATED = Rule("repeated_row", "removed", "", "row <> first_row",
                "Every column equals an earlier row, so it adds nothing.")
UNKNOWN_PATIENT = Rule("unknown_patient", "rejected", "PATIENT", "known_patient IS NULL",
                       "We can't use a record that belongs to nobody in patients.csv.")
CODE_WHY = "The code does not have the shape this kind of code always has."


def date_rules(column: str) -> list[Rule]:
    """Return the rules for the date in a START or DATE column, which SQL below calls day."""
    return [
        Rule("date_impossible", "rejected", column, f"{column} IS NOT NULL AND day IS NULL",
             "No such day exists, or the format is not YYYY-MM-DD, so the row is damaged."),
        Rule("date_in_future", "rejected", column, "day > as_of()", "It can't have happened yet."),
        Rule("date_before_birth", "rejected", column, "day < birth",
             "It can't have happened before the patient was born."),
    ]


def date_missing(column: str) -> Rule:
    return Rule("date_missing", "rejected", column, f"{column} IS NULL",
                "Without a date we can't tell if it came before or after anything.")


STOP_UNUSABLE = Rule("stop_unusable", "repaired", "STOP", "STOP IS NOT NULL AND stop_day IS NULL",
                     "The end date is impossible, in the future or before the start, so we blank it.")

RULES = {
    "patients": [
        REPEATED,
        Rule("patient_id_missing", "rejected", "Id", "Id IS NULL",
             "No other record can belong to this patient."),
        Rule("patient_id_reused", "rejected", "Id", "row <> first_row_of_id",
             "The ID is taken by an earlier row with other details, and we keep the first."),
        Rule("birth_date_unusable", "repaired", "BIRTHDATE", "birth IS NULL",
             "We blank the birth date and keep the patient, who then matches no age rule."),
        Rule("death_date_unusable", "repaired", "DEATHDATE",
             "DEATHDATE IS NOT NULL AND death IS NULL",
             "The death date is impossible, in the future or before birth, so we blank it."),
    ],
    "conditions": [
        REPEATED,
        UNKNOWN_PATIENT,
        Rule("code_invalid", "rejected", "CODE",
             "regexp_full_match(CODE, '[0-9]{6,18}') IS NOT TRUE", CODE_WHY),
        *date_rules("START"),
        Rule("start_missing", "repaired", "START", "START IS NULL",
             "A diagnosis counts from any date, so we keep it with a blank date."),
        STOP_UNUSABLE,
    ],
    "medications": [
        REPEATED,
        UNKNOWN_PATIENT,
        Rule("code_invalid", "rejected", "CODE",
             "regexp_full_match(CODE, '[0-9]{1,8}') IS NOT TRUE", CODE_WHY),
        date_missing("START"),
        *date_rules("START"),
        STOP_UNUSABLE,
    ],
    "observations": [
        REPEATED,
        UNKNOWN_PATIENT,
        Rule("code_invalid", "rejected", "CODE",
             "(regexp_full_match(CODE, '[0-9]{1,7}-[0-9]|[0-9]{6,18}') "
             "OR CODE IN (FROM listed_labs)) IS NOT TRUE", CODE_WHY),
        date_missing("DATE"),
        *date_rules("DATE"),
        Rule("type_unknown", "rejected", "TYPE", "(kind IN ('numeric', 'text')) IS NOT TRUE",
             "We can't tell if the value is a number or a text."),
        Rule("value_missing", "rejected", "VALUE", "VALUE IS NULL", "There is no result to keep."),
        Rule("value_not_a_number", "rejected", "VALUE", "finding = 'value_not_a_number'",
             "The row says it is a number, but the value is not a plain decimal."),
        Rule("unit_missing", "rejected", "UNITS", "finding = 'unit_missing'",
             "Without a unit the number could mean anything."),
        Rule("unit_unknown", "rejected", "UNITS", "finding = 'unit_unknown'",
             "units.csv has no way to convert this unit for this lab."),
        Rule("value_out_of_range", "rejected", "VALUE", "finding = 'value_out_of_range'",
             "The number is impossible in its unit, and we can't tell which part is wrong."),
        Rule("unit_label_fixed", "repaired", "UNITS", "finding = 'unit_label_fixed'",
             "The number is impossible in its unit and fits exactly one other unit of this lab."),
        Rule("unit_converted", "repaired", "VALUE", "finding = 'unit_converted'",
             "The number was in another unit, so we converted it to the lab's standard unit."),
        Rule("text_withheld", "withheld", "VALUE",
             "kind = 'text' AND (CODE, VALUE) NOT IN (FROM common_text)",
             "Too few patients share this exact text, so it could point to one of them."),
    ],
}


@dataclass(frozen=True)
class Unit:
    """One row of units.csv."""

    unit: str
    factor: Decimal
    offset: Decimal
    decimals: int
    low: Decimal | None
    high: Decimal | None
    fix_label: bool

    def fits(self, value: Decimal) -> bool:
        return (self.low is None or value >= self.low) and (self.high is None or value <= self.high)

    def converts(self) -> bool:
        return self.factor != 1 or self.offset != 0

    def standard(self, value: Decimal) -> float:
        """Return the value in the standard unit, rounded half up only when it was converted."""
        if self.converts():
            step = Decimal(1).scaleb(-self.decimals)  # 0.1 for 1 decimal
            value = (value * self.factor + self.offset).quantize(step, ROUND_HALF_UP)
        return float(value)


def read_units() -> dict[str, dict[str, Unit]]:
    """Read units.csv as {lab code: {label in lower case: Unit}}."""
    labs = {}
    for line, row in enumerate(rule_rows("units.csv"), start=2):
        try:
            low, high = (Decimal(row[name]) if row[name] else None for name in ("low", "high"))
            unit = Unit(row["unit"], Decimal(row["factor"]), Decimal(row["offset"]),
                        int(row["decimals"]), low, high, {"yes": True, "no": False}[row["fix_label"]])
        except (InvalidOperation, KeyError, TypeError, ValueError):
            raise Stop(f"units.csv has a missing or wrong value on line {line}.")
        lab = labs.setdefault(row["code"], {})
        if row["label"].lower() in lab or any(other.unit != unit.unit for other in lab.values()):
            raise Stop(f"units.csv line {line} repeats a label or gives its lab a second unit.")
        lab[row["label"].lower()] = unit
    return labs


def check_number(labs, code: str | None, label: str | None, text: str) -> tuple:
    """Return what we found in one numeric result, its number and its unit."""
    # At most 15 digits before the point, because a DOUBLE can't hold more exactly.
    if not re.fullmatch(r"[+-]?([0-9]{1,15}(\.[0-9]*)?|\.[0-9]+)", text):
        return "value_not_a_number", None, None
    value = Decimal(text)
    if code not in labs:
        return "unit_not_checked", float(value), None
    if label is None:
        return "unit_missing", None, None
    unit = labs[code].get(label.lower())
    if unit is None:
        return "unit_unknown", None, None
    if unit.fits(value):
        same_spelling = unit.unit == label
        finding = "unit_converted" if unit.converts() else None if same_spelling else "unit_respelled"
        return finding, unit.standard(value), unit.unit
    others = [other for other in labs[code].values() if other is not unit and other.fits(value)]
    if unit.fix_label and len(others) == 1:
        return "unit_label_fixed", others[0].standard(value), others[0].unit
    return "value_out_of_range", None, None


def read_drugs() -> dict[str, list[str]]:
    """Read drugs.csv as {word: generic names}."""
    return {row["word"]: row["generic"].split("|") for row in rule_rows("drugs.csv")}


def generic_names(drugs: dict[str, list[str]], description: str) -> list[str]:
    """Return the generic names in a drug description, taken only from the shipped list."""
    # The longest word comes first, so "ethinyl estradiol" is never read as "estradiol".
    words = "|".join(re.escape(word) for word in sorted(drugs, key=len, reverse=True))
    text = " ".join(description.lower().split())
    found = re.findall(f"(?<![a-z0-9])(?:{words})(?![a-z0-9])", text)
    return sorted({name for word in found for name in drugs[word]})


def clean(con, settings: Settings, as_of: date) -> None:
    """Make the clean_* tables, with raw IDs and true dates, and the row_log table."""
    con.execute(f"CREATE MACRO as_of() AS DATE '{as_of}'")
    # A date is YYYY-MM-DD, alone or before a "T" or a space. TRY_CAST gives NULL for 30 February.
    con.execute("""
        CREATE MACRO to_day(text) AS CASE
            WHEN regexp_matches(text, '^(19|[2-9][0-9])[0-9]{2}-[0-9]{2}-[0-9]{2}([T ]|$)')
            THEN TRY_CAST(left(text, 10) AS DATE) END""")
    con.execute("""
        CREATE TABLE row_log (file TEXT, position BIGINT, position_kind TEXT, action TEXT, rule TEXT,
                              "column" TEXT, kept_position BIGINT);
        CREATE TABLE counted_only (item TEXT, file TEXT, rows BIGINT, codes TEXT[])""")
    clean_patients(con)
    clean_conditions(con)
    clean_medications(con)
    clean_observations(con, settings.min_count)
    count_only(con)


def check_rows(con, file: str, rows: str) -> None:
    """Make checked_FILE from a query, where ending is the first rule that ends each row."""
    endings = " ".join(f"WHEN {rule.when} THEN '{rule.name}'" for rule in RULES[file]
                       if rule.action in ("removed", "rejected"))
    con.execute(f"CREATE TABLE checked_{file} AS SELECT *, CASE {endings} END AS ending FROM ({rows})")


def keep_rows(con, file: str, columns: str) -> None:
    """Log every row a rule touched, and make clean_FILE from the rows that no rule ended."""
    for rule in RULES[file]:
        ends = rule.action in ("removed", "rejected")
        touched = f"ending = '{rule.name}'" if ends else f"ending IS NULL AND ({rule.when})"
        kept_position = "first_row" if rule is REPEATED else "NULL"
        con.execute(f"""
            INSERT INTO row_log SELECT '{file}', row, 'row', '{rule.action}', '{rule.name}',
                                       '{rule.column}', {kept_position}
            FROM checked_{file} WHERE {touched}""")
    con.execute(f"""
        CREATE TABLE clean_{file} AS SELECT {columns} FROM checked_{file} WHERE ending IS NULL;
        DROP TABLE checked_{file}""")


def first_row(file: str) -> str:
    """Return SQL for the first row with the same content. IDs ignore capital letters."""
    ids = ("Id", "PATIENT", "ENCOUNTER")
    same = ", ".join(f"lower({name})" if name in ids else name for name in LAYOUT[file])
    return f"min(row) OVER (PARTITION BY {same}) AS first_row"


# The columns that every record needs from its patient.
JOIN_PATIENT = """LEFT JOIN (SELECT patient AS known_patient, birth, death FROM clean_patients)
                  ON known_patient = lower(PATIENT)"""

# A usable end date, or NULL.
STOP_DAY = """CASE WHEN to_day(STOP) <= as_of() AND (to_day(STOP) < to_day(START)) IS NOT TRUE
                   THEN to_day(STOP) END AS stop_day"""


def clean_patients(con) -> None:
    check_rows(con, "patients", f"""
        SELECT *, {first_row("patients")}, min(row) OVER (PARTITION BY lower(Id)) AS first_row_of_id,
               CASE WHEN to_day(BIRTHDATE) <= as_of() THEN to_day(BIRTHDATE) END AS birth,
               CASE WHEN to_day(DEATHDATE) <= as_of() AND (to_day(DEATHDATE) < birth) IS NOT TRUE
                    THEN to_day(DEATHDATE) END AS death
        FROM raw_patients""")
    keep_rows(con, "patients", """
        lower(Id) AS patient, concat(PREFIX, FIRST, LAST, SUFFIX, MAIDEN) <> '' AS has_name,
        ADDRESS IS NOT NULL AS has_address, SSN IS NOT NULL AS has_ssn,
        DRIVERS IS NOT NULL AS has_drivers, PASSPORT IS NOT NULL AS has_passport,
        GENDER AS sex, RACE AS race, ETHNICITY AS ethnicity, MARITAL AS marital, birth, death""")


def clean_conditions(con) -> None:
    check_rows(con, "conditions", f"""
        SELECT *, {first_row("conditions")}, to_day(START) AS day, {STOP_DAY}
        FROM raw_conditions {JOIN_PATIENT}""")
    keep_rows(con, "conditions", """
        known_patient AS patient, lower(ENCOUNTER) AS encounter, CODE AS code, birth, day, stop_day""")


def clean_medications(con) -> None:
    drugs = read_drugs()
    described = con.execute(
        "SELECT DISTINCT DESCRIPTION FROM raw_medications WHERE DESCRIPTION IS NOT NULL").fetchall()
    make_table(con, "drug_names", {"described": "TEXT", "found": "TEXT[]"},
               [(text, generic_names(drugs, text)) for (text,) in described])
    check_rows(con, "medications", f"""
        SELECT *, {first_row("medications")}, to_day(START) AS day, {STOP_DAY}
        FROM raw_medications {JOIN_PATIENT}
        LEFT JOIN drug_names ON described = DESCRIPTION""")
    keep_rows(con, "medications", """
        known_patient AS patient, lower(ENCOUNTER) AS encounter, lower(PAYER) AS payer, CODE AS code,
        coalesce(found, []) AS generics, birth, death, day, stop_day,
        CASE WHEN regexp_full_match(DISPENSES, '[0-9]+') THEN TRY_CAST(DISPENSES AS INTEGER) END
            AS dispenses,
        CASE WHEN regexp_full_match(REASONCODE, '[0-9]{6,18}') THEN REASONCODE END AS reason_code""")


def clean_observations(con, min_count: int) -> None:
    labs = read_units()
    make_table(con, "listed_labs", {"code": "TEXT"}, [(code,) for code in labs])
    # Many rows share a lab, unit and value, so check each different result only once.
    results = con.execute("""
        SELECT DISTINCT CODE, UNITS, VALUE FROM raw_observations
        WHERE lower(TYPE) = 'numeric' AND VALUE IS NOT NULL""").fetchall()
    make_table(con, "numbers", {"lab": "TEXT", "label": "TEXT", "written": "TEXT",
                                "finding": "TEXT", "number": "DOUBLE", "unit": "TEXT"},
               [(*result, *check_number(labs, *result)) for result in results])
    check_rows(con, "observations", f"""
        SELECT *, {first_row("observations")}, to_day(DATE) AS day, lower(TYPE) AS kind
        FROM raw_observations {JOIN_PATIENT}
        LEFT JOIN numbers ON lab = CODE AND label IS NOT DISTINCT FROM UNITS
                         AND written = CASE WHEN lower(TYPE) = 'numeric' THEN VALUE END""")
    con.execute("""
        CREATE TABLE common_text AS SELECT CODE, VALUE FROM checked_observations
        WHERE ending IS NULL AND kind = 'text'
        GROUP BY ALL HAVING count(DISTINCT known_patient) >= $min_count""", {"min_count": min_count})
    keep_rows(con, "observations", """
        known_patient AS patient, lower(ENCOUNTER) AS encounter, CODE AS code, birth, death, day,
        DATE AS written_date, hash(VALUE) AS written_value, finding, number, unit,
        CASE WHEN (CODE, VALUE) IN (FROM common_text) AND kind = 'text' THEN VALUE END AS text_value""")


def count_only(con) -> None:
    """Count what the report mentions but the rules leave alone."""
    con.execute("""
        INSERT INTO counted_only
        SELECT 'after_death', 'medications', count(*), NULL FROM clean_medications WHERE day > death
        UNION ALL
        SELECT 'after_death', 'observations', count(*), NULL FROM clean_observations WHERE day > death
        UNION ALL
        SELECT 'encounter_blank', 'observations', count(*), NULL
        FROM clean_observations WHERE encounter IS NULL
        UNION ALL
        SELECT 'same_time_different_value', 'observations', count(*), NULL FROM (
            FROM clean_observations SELECT 1 GROUP BY patient, written_date, code
            HAVING count(DISTINCT written_value) > 1)
        UNION ALL
        SELECT 'drug_not_listed', 'medications', count(*), list_sort(list(DISTINCT code))
        FROM clean_medications WHERE len(generics) = 0
        UNION ALL
        SELECT item, 'observations', count(code),
               list_sort(list(DISTINCT code) FILTER (code IS NOT NULL))
        FROM (VALUES ('unit_respelled'), ('unit_not_checked')) items(item)
        LEFT JOIN clean_observations ON finding = item GROUP BY item""")
