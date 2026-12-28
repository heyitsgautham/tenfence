"""The ordered cleaning rules for each file, and the log of every row they touch.

To add a rule, add one entry to RULES.
Rules that reject or remove a row run in the order listed, and the first one that fits wins.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from tenfence.load import LAYOUT
from tenfence.question import ETHNICITIES, RACES
from tenfence.settings import AGE_SCORES, CODE_SHAPES, LONG_NUMBER, Stop, rule_rows, shipped_codes
from tenfence.store import make_table


@dataclass(frozen=True)
class Rule:
    """One cleaning rule. The action is rejected, removed, repaired, withheld or noted."""

    name: str
    action: str
    column: str  # the source column, or blank when the rule is about the whole row
    when: str  # SQL that is true for a row the rule touches
    why: str


REPEATED = Rule("repeated_row", "removed", "", "row <> first_row",
                "Every column equals an earlier row, so it adds nothing.")
UNKNOWN_PATIENT = Rule("unknown_patient", "rejected", "PATIENT", "known_patient IS NULL",
                       "We can't use a record that belongs to nobody in patients.csv.")


def code_invalid(kind: str) -> Rule:
    fits = f"regexp_full_match(CODE, '{CODE_SHAPES[kind]}')"
    if kind == "lab":
        fits += " OR CODE IN (FROM listed_labs)"  # such as QALY
    return Rule("code_invalid", "rejected", "CODE",
                f"({fits}) IS NOT TRUE OR CODE NOT IN (FROM shipped_codes) "
                "AND (replace(CODE, '-', '') IN (FROM long_id_numbers) "
                "OR one_id(PATIENT) || ' ' || replace(CODE, '-', '') IN (FROM own_id_numbers))",
                "The code has the wrong shape, or it is the ID number or birth date of a patient. "
                f"A number under {LONG_NUMBER} digits counts only if it belongs to the patient in the row.")


def date_rules(column: str) -> list[Rule]:
    """Return the rules for the date in a START or DATE column, which SQL below calls day."""
    return [
        Rule("date_impossible", "rejected", column, f"{column} IS NOT NULL AND day IS NULL",
             "No such day or time exists, or it is before 1900, or the format is not YYYY-MM-DD, "
             "so we treat the row as damaged."),
        Rule("date_in_future", "rejected", column, "day > as_of()", "It can't have happened yet."),
        Rule("date_before_birth", "rejected", column, "day < birth",
             "It can't have happened before the patient was born."),
    ]


def date_missing(column: str) -> Rule:
    return Rule("date_missing", "rejected", column, f"{column} IS NULL",
                "Without a date we can't tell if it came before or after anything.")


STOP_UNUSABLE = Rule("stop_unusable", "repaired", "STOP", "STOP IS NOT NULL AND stop_day IS NULL",
                     "The end date is impossible, in the future, or before the start or the birth, so we blank it.")

RULES = {
    "patients": [
        Rule("patient_id_missing", "rejected", "Id", "Id IS NULL",
             "No other record can belong to this patient."),
        Rule("patient_id_reused", "rejected", "Id", "first_row <> first_row_of_id",
             "The ID is taken by an earlier row with other details, and we keep the first."),
        REPEATED,
        Rule("birth_date_unusable", "repaired", "BIRTHDATE", "birth IS NULL",
             "We blank the birth date and keep the patient, who then matches no age rule."),
        Rule("death_date_unusable", "repaired", "DEATHDATE",
             "DEATHDATE IS NOT NULL AND death IS NULL",
             "The death date is impossible, in the future or before birth, so we blank it."),
        Rule("sex_unknown", "repaired", "GENDER", "upper(GENDER) NOT IN ('F', 'M')",
             "We only know F and M, so we blank anything else."),
        Rule("race_unknown", "repaired", "RACE", f"lower(RACE) NOT IN {RACES}",
             "It is not on our list and could be anything, even a name, so it becomes other."),
        Rule("ethnicity_unknown", "repaired", "ETHNICITY", f"lower(ETHNICITY) NOT IN {ETHNICITIES}",
             "It is not on our list and could be anything, even a name, so it becomes other."),
    ],
    "conditions": [
        UNKNOWN_PATIENT,
        code_invalid("diagnosis"),
        *date_rules("START"),
        REPEATED,
        Rule("start_missing", "repaired", "START", "START IS NULL",
             "A diagnosis counts from any date, so we keep it with a blank date."),
        STOP_UNUSABLE,
    ],
    "medications": [
        UNKNOWN_PATIENT,
        code_invalid("drug"),
        date_missing("START"),
        *date_rules("START"),
        Rule("drug_name_and_code_clash", "rejected", "DESCRIPTION", "finding = 'drug_name_and_code_clash'",
             "The name and the code are for two different drugs, and we can't tell which one is wrong."),
        REPEATED,
        STOP_UNUSABLE,
        Rule("drug_not_listed", "noted", "DESCRIPTION", "len(generics) = 0",
             "Neither the name nor the code is in drugs.csv. Ask for these by their code."),
        Rule("drug_left_out", "noted", "DESCRIPTION", "finding = 'drug_left_out'",
             "The name and the code share a drug, but one of them leaves another out, so we count all of them."),
    ],
    "observations": [
        UNKNOWN_PATIENT,
        code_invalid("lab"),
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
             "The number is outside the widest range we accept in this unit, and we can't tell which "
             "part is wrong."),
        REPEATED,
        Rule("type_fixed", "repaired", "TYPE", "kind <> lower(TYPE)",
             "units.csv lists this lab as a number, so the type is wrong and not the value."),
        Rule("unit_assumed", "repaired", "UNITS", "finding = 'unit_assumed'",
             "The unit is blank, and units.csv says what a blank means for this lab. "
             "Only HbA1c has such a row, because the brief says it is measured in %."),
        Rule("unit_label_fixed", "repaired", "UNITS", "finding = 'unit_label_fixed'",
             "The number is outside our range for its unit and fits exactly one other unit of this lab."),
        Rule("unit_converted", "repaired", "VALUE", "finding = 'unit_converted'",
             "The number was in another unit, so we converted it to the lab's standard unit."),
        Rule("age_in_scores", "withheld", "VALUE", f"CODE IN {AGE_SCORES}",
             "QALY and DALY add up to the patient's age, which we cap at 90, so we blank both."),
        Rule("text_withheld", "withheld", "VALUE",
             "kind = 'text' AND category IS NULL",
             "texts.csv does not list this text for this lab, so it could be anything, even a name."),
        Rule("unit_not_checked", "withheld", "VALUE", "finding = 'unit_not_checked'",
             "The lab is not in units.csv, so nobody can ask about its number."),
    ],
}

# What the report counts and nobody changes: the item, the file, the rows in SQL, and what it means.
COUNTED_ONLY = [
    ("after_death", "medications", "clean_medications WHERE day > death",
     "Dated after the patient's death date."),
    ("after_death", "observations", "clean_observations WHERE day > death",
     "Dated after the patient's death date."),
    ("encounter_blank", "observations", "clean_observations WHERE encounter IS NULL",
     "No encounter ID."),
    ("same_time_different_value", "observations",
     # The source uses 5767-9 for both the look and the smell of urine, so two values are normal.
     """(SELECT code FROM clean_observations WHERE code <> '5767-9'
         GROUP BY patient, written_date, code HAVING count(DISTINCT written_value) > 1)""",
     "Groups of rows with the same patient, time and lab but different values. "
     "We can't tell which is right, so we keep them all."),
    ("unit_respelled", "observations", "clean_observations WHERE finding = 'unit_respelled'",
     "The unit label is another spelling of the standard unit."),
    *[(f"{column}_blank", "patients", f"(SELECT NULL AS code FROM clean_patients WHERE {column} IS NULL)",
       "The field is blank, or we blanked it, so the patient matches no question about it.")
      for column in ("sex", "race", "ethnicity", "birth")],
    *[(f"rare_{column}", "patients",
       f"""(SELECT NULL AS code FROM clean_patients c JOIN hidden_patients ON raw = patient
            JOIN truth.patients t USING (patient_id) WHERE c.{column} IS DISTINCT FROM t.{column})""",
       "Too few patients share the value, so it became other, or blank if other is still too small.")
      for column in ("race", "ethnicity")],
]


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
    # At most 7 digits before the point, after any leading zeros. No lab needs more, and a longer number may be somebody's ID.
    if not re.fullmatch(r"[+-]?0*([0-9]{1,7}(\.[0-9]*)?|\.[0-9]+)", text):
        return "value_not_a_number", None, None
    value = Decimal(repr(float(text)))  # as precise as the store, so 20.0000000000000001 is 20
    units = labs.get(code, {})
    unit = units.get((label or "").lower())  # units.csv may say what a blank label means
    if unit is None and label is None:
        return "unit_missing", None, None
    if not units:
        return "unit_not_checked", None, None
    if unit is None:
        return "unit_unknown", None, None
    if unit.fits(value):
        finding = None
        if label is None:
            finding = "unit_assumed"
        elif unit.converts():
            finding = "unit_converted"
        elif unit.unit != label:
            finding = "unit_respelled"
        return finding, unit.standard(value), unit.unit
    others = [other for other in units.values() if other is not unit and other.fits(value)]
    if unit.fix_label and len(others) == 1:
        return "unit_label_fixed", others[0].standard(value), others[0].unit
    return "value_out_of_range", None, None


def read_drugs() -> dict[str, list[str]]:
    """Read drugs.csv as {name, brand or RxNorm code: generic names}."""
    return {row["word"]: row["generic"].split("|") for row in rule_rows("drugs.csv")}


def only_words(text: str) -> str:
    """Return lower-case letters and digits with single spaces, so "Actoplus-Met" is "actoplus met"."""
    return " ".join(re.findall("[a-z0-9]+", text.lower()))


def generic_names(
    drugs: dict[str, list[str]], code: str | None, description: str | None
) -> tuple[list[str], str | None]:
    """Return every generic name that a drug's name or its code gives, and what is wrong if they differ."""
    # The longest word comes first, so "ethinyl estradiol" is never read as "estradiol".
    named = {only_words(word): generics for word, generics in drugs.items() if not word.isdigit()}
    words = "|".join(sorted(named, key=len, reverse=True))
    text = only_words(description or "")
    found = {name for word in re.findall(rf"\b(?:{words})\b", text) for name in named[word]}
    # The research question depends on metformin, so also find it in "MetforminHCl" or "Metformin500".
    if "metformin" in text:
        found.add("metformin")
    coded = set(drugs.get(code, []))
    finding = None
    if found and coded and found != coded:
        finding = "drug_left_out" if found & coded else "drug_name_and_code_clash"
    return sorted(found | coded), finding


def clean(con, as_of: date) -> None:
    """Make the clean_* tables, with raw IDs and true dates, and the row_log table."""
    con.execute(f"CREATE MACRO as_of() AS DATE '{as_of}'")
    # A day, then perhaps T or a space with a real time and time zone, then nothing else.
    # TRY_CAST gives NULL for 30 February.
    con.execute("""
        CREATE MACRO to_day(text) AS CASE
            WHEN regexp_full_match(text, '(19|[2-9][0-9])[0-9]{2}-[0-9]{2}-[0-9]{2}'
                || '([T ]([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9](\\.[0-9]+)?)?'
                || '(Z|[+-](0[0-9]|1[0-4]):[0-5][0-9])?)?')
            THEN TRY_CAST(left(text, 10) AS DATE) END""")
    # Capital letters don't matter in a UUID. In any other ID they can mean another person.
    con.execute("""
        CREATE MACRO one_id(id) AS CASE
            WHEN regexp_full_match(lower(id), '[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}')
            THEN lower(id) ELSE id END""")
    con.execute("""
        CREATE TABLE row_log (file TEXT, position BIGINT, position_kind TEXT, action TEXT, rule TEXT,
                              "column" TEXT, kept_position BIGINT)""")
    labs = read_units()
    make_table(con, "listed_labs", {"code": "TEXT"}, [(code,) for code in labs])
    find_id_numbers(con)
    clean_patients(con)
    clean_conditions(con)
    clean_medications(con)
    clean_observations(con, labs)


def find_id_numbers(con) -> None:
    """List the digits of ID numbers and birth dates, because one typed as a code looks like a code."""
    con.execute(f"""
        CREATE TABLE id_numbers AS SELECT one_id(Id) AS patient,
            regexp_replace(unnest([Id, SSN, DRIVERS, PASSPORT, left(BIRTHDATE, 10)]), '[^0-9]', '', 'g') AS number
        FROM raw_patients;
        CREATE TABLE long_id_numbers AS
            SELECT DISTINCT number FROM id_numbers WHERE len(number) >= {LONG_NUMBER};
        CREATE TABLE own_id_numbers AS
            SELECT DISTINCT patient || ' ' || number FROM id_numbers WHERE patient IS NOT NULL AND number <> '';
        DROP TABLE id_numbers""")
    # A code that we ship stays, because it can equal somebody's number by chance.
    make_table(con, "shipped_codes", {"code": "TEXT"}, [(code,) for code in shipped_codes()])


def check_rows(con, file: str, rows: str) -> None:
    """Make checked_FILE from a query and add ended_by, the first rule that ends each row.

    A kept row has a blank ended_by. A row for a stranger has "unknown_patient".
    """
    endings = " ".join(f"WHEN {rule.when} THEN '{rule.name}'" for rule in RULES[file]
                       if rule.action in ("removed", "rejected"))
    con.execute(f"CREATE TABLE checked_{file} AS SELECT *, CASE {endings} END AS ended_by FROM ({rows})")


def keep_rows(con, file: str, columns: str) -> None:
    """Log every row a rule touched, and make clean_FILE from the rows that no rule ended."""
    for rule in RULES[file]:
        ends = rule.action in ("removed", "rejected")
        touched = f"ended_by = '{rule.name}'" if ends else f"ended_by IS NULL AND ({rule.when})"
        kept_position = "first_row" if rule is REPEATED else "NULL"
        con.execute(f"""
            INSERT INTO row_log SELECT '{file}', row, 'row', '{rule.action}', '{rule.name}',
                                       '{rule.column}', {kept_position}
            FROM checked_{file} WHERE {touched}""")
    con.execute(f"""
        CREATE TABLE clean_{file} AS SELECT {columns} FROM checked_{file} WHERE ended_by IS NULL;
        DROP TABLE checked_{file}""")


def first_row(file: str) -> str:
    """Return SQL for the first row with the same content."""
    ids = ("Id", "PATIENT", "ENCOUNTER", "PAYER")
    same = ", ".join(f"one_id({name})" if name in ids else name for name in LAYOUT[file])
    return f"min(row) OVER (PARTITION BY {same}) AS first_row"


# The columns that every record needs from its patient.
JOIN_PATIENT = """LEFT JOIN (SELECT patient AS known_patient, birth, death FROM clean_patients)
                  ON known_patient = one_id(PATIENT)"""

# A usable end date, or NULL.
STOP_DAY = """CASE WHEN to_day(STOP) <= as_of()
                        AND (to_day(STOP) < to_day(START) OR to_day(STOP) < birth) IS NOT TRUE
                   THEN to_day(STOP) END AS stop_day"""


def clean_patients(con) -> None:
    check_rows(con, "patients", f"""
        SELECT *, {first_row("patients")}, min(row) OVER (PARTITION BY one_id(Id)) AS first_row_of_id,
               CASE WHEN to_day(BIRTHDATE) <= as_of() THEN to_day(BIRTHDATE) END AS birth,
               CASE WHEN to_day(DEATHDATE) <= as_of() AND (to_day(DEATHDATE) < birth) IS NOT TRUE
                    THEN to_day(DEATHDATE) END AS death
        FROM raw_patients""")
    keep_rows(con, "patients", f"""
        one_id(Id) AS patient, concat(PREFIX, FIRST, LAST, SUFFIX, MAIDEN) <> '' AS has_name,
        ADDRESS IS NOT NULL AS has_address, SSN IS NOT NULL AS has_ssn,
        DRIVERS IS NOT NULL AS has_drivers, PASSPORT IS NOT NULL AS has_passport,
        CASE WHEN upper(GENDER) IN ('F', 'M') THEN upper(GENDER) END AS sex,
        CASE WHEN lower(RACE) NOT IN {RACES} THEN 'other' ELSE lower(RACE) END AS race,
        CASE WHEN lower(ETHNICITY) NOT IN {ETHNICITIES} THEN 'other' ELSE lower(ETHNICITY) END AS ethnicity,
        birth, death""")


def clean_conditions(con) -> None:
    check_rows(con, "conditions", f"""
        SELECT *, {first_row("conditions")}, to_day(START) AS day, {STOP_DAY}
        FROM raw_conditions {JOIN_PATIENT}""")
    keep_rows(con, "conditions", """
        known_patient AS patient, one_id(ENCOUNTER) AS encounter, CODE AS code, birth, day, stop_day""")


def clean_medications(con) -> None:
    drugs = read_drugs()
    described = con.execute("SELECT DISTINCT CODE, DESCRIPTION FROM raw_medications").fetchall()
    make_table(con, "drug_names", {"drug_code": "TEXT", "described": "TEXT", "generics": "TEXT[]", "finding": "TEXT"},
               [(*drug, *generic_names(drugs, *drug)) for drug in described])
    check_rows(con, "medications", f"""
        SELECT *, {first_row("medications")}, to_day(START) AS day, {STOP_DAY}
        FROM raw_medications {JOIN_PATIENT}
        JOIN drug_names ON drug_code IS NOT DISTINCT FROM CODE
                       AND described IS NOT DISTINCT FROM DESCRIPTION""")
    keep_rows(con, "medications", """
        known_patient AS patient, one_id(ENCOUNTER) AS encounter, CODE AS code, generics, finding, birth, death,
        day, stop_day""")


def clean_observations(con, labs: dict[str, dict[str, Unit]]) -> None:
    con.execute("""
        CREATE VIEW typed_observations AS SELECT *,
            CASE WHEN lower(TYPE) = 'text' AND CODE IN (FROM listed_labs) THEN 'numeric'
                 ELSE lower(TYPE) END AS kind
        FROM raw_observations""")
    # Many rows share a lab, unit and value, so check each different result only once.
    results = con.execute("""
        SELECT DISTINCT CODE, UNITS, VALUE FROM typed_observations
        WHERE kind = 'numeric' AND VALUE IS NOT NULL""").fetchall()
    make_table(con, "numbers", {"lab": "TEXT", "label": "TEXT", "written": "TEXT",
                                "finding": "TEXT", "number": "DOUBLE", "unit": "TEXT"},
               [(*result, *check_number(labs, *result)) for result in results])
    make_table(con, "texts", {"text_code": "TEXT", "category": "TEXT"},
               [(row["code"], row["value"]) for row in rule_rows("texts.csv")])
    check_rows(con, "observations", f"""
        SELECT *, {first_row("observations")}, to_day(DATE) AS day
        FROM typed_observations {JOIN_PATIENT}
        LEFT JOIN numbers ON lab = CODE AND label IS NOT DISTINCT FROM UNITS
                         AND written = CASE WHEN kind = 'numeric' THEN VALUE END
        LEFT JOIN texts ON text_code = CODE AND lower(category) = lower(VALUE)""")
    keep_rows(con, "observations", f"""
        known_patient AS patient, one_id(ENCOUNTER) AS encounter, CODE AS code, birth, death, day,
        DATE AS written_date, hash(VALUE) AS written_value, finding,
        CASE WHEN CODE NOT IN {AGE_SCORES} THEN number END AS number, unit,
        CASE WHEN kind = 'text' THEN category END AS text_value""")
