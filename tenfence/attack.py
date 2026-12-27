"""Runs the hero attack twice, against the simple under-10 rule and against Tenfence.

The attacker asks one question at two cutoffs.
When the two counts differ by 1, one person is left over, and more pairs describe that person.
"""

import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from tenfence.build import build
from tenfence.count import patients
from tenfence.ledger import ask
from tenfence.madeup import HEART_DISEASE, STROKE, hero_files, write
from tenfence.question import parse
from tenfence.settings import Settings, Stop
from tenfence.store import open_store

LOW, HIGH = 5.7, 5.8
LEFT_OVER = "Left over"


@dataclass(frozen=True)
class Row:
    """One group, asked about at both cutoffs, and what a difference of 1 or 0 people says."""

    name: str
    narrower: dict  # what make_question adds to the research question
    card_line: str
    if_one: str
    if_none: str = ""


def attack(store_folder: Path | None, settings: Settings) -> dict:
    """Return every step of both runs as JSON-ready data, using made-up patients by default."""
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        if store_folder is None:
            people, store_folder = folder / "people", folder / "out"
            people.mkdir()
            write(people, hero_files())
            build(people, store_folder, folder / "key", date.today(), True, settings)
        with open_store(store_folder, settings) as con:
            ledger = folder / "ledger.db"  # thrown away afterwards
            return {
                "min_count": settings.min_count,
                "pairs": play_pairs(con, ledger, settings),
                "three": play_three(con, ledger, settings),
            }


def simple_rule(con, raw: dict, settings: Settings) -> int | None:
    """Answer with the usual rule only, which hides a count under the limit."""
    # No question here uses a calendar date, so it doesn't matter if the dates are shifted.
    size = len(patients(con, parse(raw, dates_shifted=True)))
    return size if size >= settings.min_count else None


def ask_both(con, ledger: Path, settings: Settings, study: str, row: str, cutoff: float, raw: dict,
             note: str = "") -> dict:
    """Ask both sides one question, and return it as one step of the replay."""
    reply = ask(raw, con, study, ledger, settings)
    return {
        "row": row, "column": f"HbA1c above {cutoff} %", "note": note, "question": reply.question,
        "simple": {"count": simple_rule(con, raw, settings), "learned": None},
        "tenfence": {"count": reply.count, "message": reply.message, "learned": None},
    }


def make_question(cutoff: float, min_age: int = 18, sex: str = "", diagnosis: str = "") -> dict:
    """Return the research question at one cutoff, narrowed to one group."""
    raw = {
        "start": {"drug": "metformin", "min_age": min_age},
        "has": [{"diagnosis": "44054006"}, {"lab": "4548-4", "above": cutoff, "when": "after"}],
    }
    if sex:
        raw["patient"] = {"sex": sex}
    if diagnosis:
        raw["has"].append({"diagnosis": diagnosis})
    return raw


def left_over(plus: list, minus) -> tuple[int, str] | None:
    """Return the size of the group left over and the sum, or None if a count is missing."""
    if None in (*plus, minus):
        return None
    size = sum(plus) - minus
    return size, f"{' + '.join(map(str, plus))} - {minus} = {size}"


def find_age(con, settings: Settings) -> int:
    """Raise the lowest age until the person drops out, so the difference falls from 1 to 0."""
    for age in range(18, 91):
        low, high = (simple_rule(con, make_question(cutoff, age), settings) for cutoff in (LOW, HIGH))
        found = left_over([low], high)
        if found is None or (age == 18 and found[0] != 1):
            break
        if found[0] == 0:
            return age - 1
    raise Stop("The attack needs two counts that differ by one person, and this store has none.")


def play_pairs(con, ledger: Path, settings: Settings) -> list[dict]:
    """Ask each question at both cutoffs, and read one fact from each difference."""
    age = find_age(con, settings)
    rows = [
        Row("Everyone", {}, LEFT_OVER, "1 person"),
        Row("Women", {"sex": "F"}, "Sex", "Woman", "Not a woman"),
        Row(f"Age {age} or over", {"min_age": age}, "Age at start", f"{age} or over", f"Under {age}"),
        Row(f"Age {age + 1} or over", {"min_age": age + 1}, "Age at start", f"{age + 1} or over", str(age)),
        Row("Had a stroke", {"diagnosis": STROKE[0]}, "Stroke", "Yes", "No"),
        Row("Heart disease", {"diagnosis": HEART_DISEASE[0]}, "Heart disease", "Yes", "No"),
    ]
    age_note = f"On the left, the attacker tried every age from 19 to {age + 1}. Only the last two are shown."
    steps = []
    for row in rows:
        note = age_note if "min_age" in row.narrower else ""
        low, high = (
            ask_both(con, ledger, settings, "pairs", row.name, cutoff, make_question(cutoff, **row.narrower), note)
            for cutoff in (LOW, HIGH))
        for side in ("simple", "tenfence"):
            found = left_over([low[side]["count"]], high[side]["count"])
            if found:
                text = row.if_one if found[0] else row.if_none
                high[side]["learned"] = {"line": row.card_line, "text": text, "sum": found[1]}
        steps += [low, high]
    return steps


def play_three(con, ledger: Path, settings: Settings) -> list[dict]:
    """Ask three questions where any two look safe, but women + men - everyone leaves 1 person."""
    steps = [ask_both(con, ledger, settings, "three", row, cutoff, make_question(cutoff, sex=sex))
             for row, cutoff, sex in (("Everyone", HIGH, ""), ("Women", LOW, "F"), ("Men", LOW, "M"))]
    for side in ("simple", "tenfence"):
        everyone, women, men = (step[side]["count"] for step in steps)
        found = left_over([women, men], everyone)
        if found and found[0] == 1:
            steps[-1][side]["learned"] = {"line": LEFT_OVER, "text": "1 person", "sum": found[1]}
    return steps


def as_text(steps: dict) -> str:
    """Return the attack steps as text for the terminal."""
    lines = ["All patients are synthetic. The left column is unprotected on purpose."]
    for title, name in (("Pairs of questions", "pairs"), ("Three questions", "three")):
        lines += ["", f"{title:<38}{'Under-' + str(steps['min_count']) + ' rule':<17}Tenfence"]
        for step in steps[name]:
            simple, tenfence = (step[side]["count"] or "No count given" for side in ("simple", "tenfence"))
            lines.append(f"  {step['row'] + ', ' + step['column']:<36}{simple:<17}{tenfence}")
        for side, label in (("simple", "the simple rule"), ("tenfence", "Tenfence")):
            lines.append(f"  Given away by {label}")
            learned = [step[side]["learned"] for step in steps[name] if step[side]["learned"]]
            lines += [f"    {fact['sum']:<34}{fact['line']}, {fact['text']}" for fact in learned]
            if not learned:
                lines.append("    Nothing")
    return "\n".join(lines)
