"""Turns a question into the set of patients who match it."""

from tenfence.question import Has, Question, Start

# For each kind of record, its table and its columns for the day and the age on that day.
RECORDS = {
    "diagnosis": ("conditions", "start_date", "age_at_start"),
    "drug": ("medications", "start_date", "age_at_start"),
    "lab": ("observations", "date", "age"),
}
# How a record's day must compare with the patient's start day.
COMPARE = {"before": "<", "on_or_before": "<=", "after": ">", "on_or_after": ">="}


def everyone(con, schema: str = "main") -> frozenset[str]:
    """Return the made-up ID of every patient."""
    return ids(con, f"SELECT patient_id FROM {schema}.patients", [])


def patients(con, question: Question, schema: str = "main") -> frozenset[str]:
    """Return the made-up IDs of the patients who match the question.

    Each block gives its own set of patients, and a patient must fit every block.
    """
    found = everyone(con, schema)
    if question.start:
        found &= started(con, question.start, schema)
    if question.patient:
        rule = question.patient
        where, values = conditions_sql({"sex =": rule.sex, "race =": rule.race, "ethnicity =": rule.ethnicity})
        found &= ids(con, f"SELECT patient_id FROM {schema}.patients WHERE {where}", values)
    for has in question.has:
        matched = having(con, has, question.start, schema)
        found = found - matched if has.absent else found & matched
    return found


def started(con, start: Start, schema: str) -> frozenset[str]:
    """Return the patients whose first matching record fits the start block."""
    first_days, values = start_days(start, schema)
    where, limits = conditions_sql({
        "start_age >=": start.min_age,
        "start_age <=": start.max_age,
        "start_day >=": start.on_or_after,
        "start_day <": start.before,
    })
    return ids(con, f"SELECT patient_id FROM ({first_days}) WHERE {where}", values + limits)


def having(con, has: Has, start: Start | None, schema: str) -> frozenset[str]:
    """Return the patients with a record that fits every condition in one has block."""
    table, day, age = RECORDS[has.kind]
    sql, values = f"SELECT patient_id FROM {schema}.{table}", []
    if has.when != "any":
        first_days, values = start_days(start, schema)
        sql += f" JOIN ({first_days}) USING (patient_id)"
    # A blank day, age or value fails every test on it, so that record doesn't match.
    where, limits = conditions_sql({
        **result_limits(has),
        f"{age} >=": has.min_age,
        f"{age} <=": has.max_age,
        f"abs({day} - start_day) <=": has.within_days,
    })
    named, names = names_sql(has.kind, has.names)
    sql += f" WHERE {where} AND {named}"
    if has.when != "any":
        sql += f" AND {day} {COMPARE[has.when]} start_day"
    sql += " GROUP BY patient_id"
    values = values + limits + names
    if has.min_times > 1:  # only then, because a record with no day still counts once
        sql += f" HAVING count(DISTINCT {day}) >= ?"
        values.append(has.min_times)
    return ids(con, sql, values)


def start_days(start: Start, schema: str) -> tuple[str, list]:
    """Return SQL for each patient's earliest dated record that matches, and its values."""
    table, day, age = RECORDS[start.kind]
    named, names = names_sql(start.kind, start.names)
    where, limits = conditions_sql(result_limits(start))
    # A patient's lowest age is the age on their earliest day.
    return (f"SELECT patient_id, min({day}) AS start_day, min({age}) AS start_age"
            f" FROM {schema}.{table} WHERE {day} IS NOT NULL AND {named} AND {where} GROUP BY patient_id"), names + limits


def result_limits(block: Start | Has) -> dict:
    """Return the tests on a lab's result, which are all empty for a drug or a diagnosis."""
    return {"text_value =": block.text, "value >": block.above, "value >=": block.at_least,
            "value <": block.below, "value <=": block.at_most}


def names_sql(kind: str, names: tuple[str, ...]) -> tuple[str, list]:
    """Return SQL that is true for a record with any of these names, and its values."""
    if kind == "drug":  # a drug can be asked for by generic name or by code
        return "(list_contains(?, code) OR list_has_any(generics, ?))", [list(names), list(names)]
    return "list_contains(?, code)", [list(names)]


def conditions_sql(limits: dict) -> tuple[str, list]:
    """Join the tests that have a limit with AND, and return them with their limits."""
    used = {test: limit for test, limit in limits.items() if limit is not None}
    return " AND ".join(f"{test} ?" for test in used) or "true", list(used.values())


def ids(con, sql: str, values: list) -> frozenset[str]:
    return frozenset(row[0] for row in con.execute(sql, values).fetchall())
