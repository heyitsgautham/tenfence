"""Runs the hero attack twice, against the simple under-10 rule and against Tenfence.

The attacker asks one question at two cutoffs.
When the two counts differ by 1, one person is left over, and more pairs describe that person.
"""

import tempfile
from datetime import date
from pathlib import Path

from tenfence.build import build
from tenfence.count import patients
from tenfence.ledger import ask
from tenfence.madeup import hero_people
from tenfence.question import parse
from tenfence.settings import Settings, Stop
from tenfence.store import open_store

LOW, HIGH = 5.7, 5.8
STROKE, HEART_DISEASE = "230690007", "53741008"
LEFT_OVER = "Left over"


def attack(store_folder: Path | None, settings: Settings) -> dict:
    """Return every step of both runs as JSON-ready data, using made-up patients by default."""
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        if store_folder is None:
            people, store_folder = folder / "people", folder / "out"
            people.mkdir()
            hero_people(people)
            build(people, store_folder, folder / "key", date.today(), True, settings)
        with open_store(store_folder, settings) as con:
            shifted = con.execute("SELECT dates_shifted FROM build_info").fetchone()[0]

            def simple(raw):
                size = len(patients(con, parse(raw, shifted)))
                return size if size >= settings.min_count else None

            def play(study, questions):
                """Ask both sides the same questions, with a new ledger that is thrown away."""
                steps = []
                for row, cutoff, raw, note in questions:
                    reply = ask(raw, con, study, folder / "ledger.db", settings)
                    steps.append({
                        "row": row, "column": f"HbA1c above {cutoff} %", "note": note,
                        "question": reply.question,
                        "simple": {"count": simple(raw), "learned": None},
                        "tenfence": {"count": reply.count, "message": reply.message, "learned": None},
                    })
                return steps

            return {
                "min_count": settings.min_count,
                "pairs": play_pairs(play, find_age(simple)),
                "three": play_three(play),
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


def find_age(count) -> int:
    """Raise the lowest age until the person drops out, so the difference falls from 1 to 0."""
    for age in range(18, 91):
        found = left_over([count(make_question(LOW, age))], count(make_question(HIGH, age)))
        if found is None or (age == 18 and found[0] != 1):
            break
        if found[0] == 0:
            return age - 1
    raise Stop("The attack needs two counts that differ by one person, and this store has none.")


def play_pairs(play, age: int) -> list[dict]:
    """Ask each question at both cutoffs, and read one fact from each difference."""
    note = f"On the left, the attacker tried every age from 19 to {age + 1}. Only the last two are shown."
    # Row name, what to add to the question, card line, then the text for a difference of 1 and 0.
    rows = [
        ("Everyone", {}, LEFT_OVER, "1 person", ""),
        ("Women", {"sex": "F"}, "Sex", "Woman", "Not a woman"),
        (f"Age {age} or over", {"min_age": age}, "Age at start", f"{age} or over", f"Under {age}"),
        (f"Age {age + 1} or over", {"min_age": age + 1}, "Age at start", f"{age + 1} or over", str(age)),
        ("Had a stroke", {"diagnosis": STROKE}, "Stroke", "Yes", "No"),
        ("Heart disease", {"diagnosis": HEART_DISEASE}, "Heart disease", "Yes", "No"),
    ]
    steps = play("pairs", [
        (row, cutoff, make_question(cutoff, **more), note if "min_age" in more else "")
        for row, more, *_ in rows for cutoff in (LOW, HIGH)
    ])
    for side in ("simple", "tenfence"):
        for number, (_, _, line, yes, no) in enumerate(rows):
            low, high = steps[2 * number][side], steps[2 * number + 1][side]
            found = left_over([low["count"]], high["count"])
            if found:
                high["learned"] = {"line": line, "text": yes if found[0] else no, "sum": found[1]}
    return steps


def play_three(play) -> list[dict]:
    """Ask three questions where any two look safe, but women + men - everyone leaves 1 person."""
    steps = play("three", [
        ("Everyone", HIGH, make_question(HIGH), ""),
        ("Women", LOW, make_question(LOW, sex="F"), ""),
        ("Men", LOW, make_question(LOW, sex="M"), ""),
    ])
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
