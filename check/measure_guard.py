"""Measures how often ordinary questions give away a small group, with and without the guard.

Run it on a built store with: uv run python check/measure_guard.py --store out

The mix was fixed before the first result:
- 200 studies, each with 15 different questions, the most that one study can have answered.
- A study picks 3 diagnoses and 2 drugs from the shipped lists, each with a count of 10 or more.
- A question joins 1, 2 or 3 of 8 pieces: those 3 diagnoses and 2 drugs, a sex, a lowest age at
  the first record of one of the diagnoses, and HbA1c above 5.7.
Nobody in these studies tries to attack. Both sides get the same questions in the same order.

A leak is a group of 1 to 9 people whose exact size is a sum of answers, each times some weight.
The number of all patients counts as an answer. find_leak looks for one without using guard.py.
"""

import argparse
import random
import time
from collections import Counter
from fractions import Fraction
from pathlib import Path

from tenfence.count import everyone, patients
from tenfence.guard import check
from tenfence.question import DIAGNOSES, GENERICS, key, parse
from tenfence.settings import load_settings
from tenfence.store import open_store

STUDIES, QUESTIONS = 200, 15


def find_leak(answers: list[frozenset], min_count: int) -> tuple[list[Fraction], frozenset] | None:
    """Return the weights and the people of one small group that the answers give away, if any.

    People with the same yes or no in every answer get the same total weight, so they form a crowd.
    A small group holds all of a crowd or none of it, so every big crowd must get the weight 0.
    Then put each small crowd in the group (1) or leave it out (0), and drop what can't be true.
    """
    crowds = {}
    for person in frozenset().union(*answers):
        crowds.setdefault(tuple(person in answer for answer in answers), set()).add(person)
    big = [crowd for crowd, people in crowds.items() if len(people) >= min_count]
    small = [crowd for crowd, people in crowds.items() if len(people) < min_count]

    known = {}  # equations that the weights must fulfil, as {position: row}, solved for position
    for crowd in big:
        known = add_equation(known, crowd, 0)
    options = [(known, 0, frozenset())]  # equations, small crowds decided so far, the group so far
    while options:
        known, decided, group = options.pop()
        if known is None or len(group) >= min_count:
            continue
        if decided < len(small):
            crowd = small[decided]
            options.append((add_equation(known, crowd, 0), decided + 1, group))
            options.append((add_equation(known, crowd, 1), decided + 1, group | crowds[crowd]))
        elif group:
            weights = [known[i][-1] if i in known else Fraction(0) for i in range(len(answers))]
            return weights, group
    return None


def add_equation(known: dict, crowd: tuple, total: int) -> dict | None:
    """Add "the weights of this crowd's answers sum to total", or return None if that can't be."""
    row = [Fraction(value) for value in (*crowd, total)]
    for position, other in known.items():
        if row[position]:
            row = [a - row[position] * b for a, b in zip(row, other)]
    new = next((i for i, value in enumerate(row[:-1]) if value), None)
    if new is None:
        return known if row[-1] == 0 else None
    row = [value / row[new] for value in row]
    solved = {position: [a - other[new] * b for a, b in zip(other, row)]
              for position, other in known.items()}
    return solved | {new: row}


def make_study(rng: random.Random, diagnoses: list[str], drugs: list[str]) -> list:
    """Return the different questions of one study."""
    picked = rng.sample(diagnoses, 3)
    pieces = [{"diagnosis": code} for code in picked]
    pieces += [{"drug": name} for name in rng.sample(drugs, 2)]
    pieces += ["sex", "age", {"lab": "4548-4", "above": 5.7}]
    questions = {}
    while len(questions) < QUESTIONS:
        raw = {"has": []}
        for piece in rng.sample(pieces, rng.choice([1, 2, 3])):
            if piece == "sex":
                raw["patient"] = {"sex": rng.choice("FM")}
            elif piece == "age":
                raw["start"] = {"diagnosis": rng.choice(picked), "min_age": rng.choice([18, 40, 60])}
            else:
                raw["has"].append(piece)
        question = parse(raw, dates_shifted=True)
        questions[key(question)] = question
    return list(questions.values())


def measure(con, min_count: int, studies: int = STUDIES) -> Counter:
    """Play every study on both sides, and count the answers and the studies that leak."""
    def common(kind, names):
        return [name for name in sorted(names)
                if len(patients(con, parse({"has": [{kind: name}]}, True))) >= min_count]

    diagnoses, drugs = common("diagnosis", DIAGNOSES), common("drug", GENERICS)
    all_people = everyone(con)
    result = Counter()
    for seed in range(studies):
        simple, guarded = [], []
        for question in make_study(random.Random(seed), diagnoses, drugs):
            group = patients(con, question)
            result["questions"] += 1
            if len(group) < min_count:
                result["small"] += 1  # the guard refuses these too, by its first rule
                continue
            simple.append(group)
            if check(all_people, guarded, group, min_count) is None:
                guarded.append(group)
        for side, answers in [("simple", simple), ("guard", guarded)]:
            result[side + " answered"] += len(answers)
            leak = find_leak([all_people, *answers], min_count)
            if leak:
                weights, group = leak
                sizes = [len(all_people), *map(len, answers)]
                assert sum(w * size for w, size in zip(weights, sizes)) == len(group)
                result[side + " leaks"] += 1
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure the guard on ordinary questions.")
    parser.add_argument("--store", type=Path, required=True, help="a built store, such as out")
    args = parser.parse_args()
    settings = load_settings()
    began = time.monotonic()
    with open_store(args.store, settings) as con:
        result = measure(con, settings.min_count)
    answered = result["simple answered"]
    print(f"{STUDIES} studies with {QUESTIONS} questions each, and nobody tries to attack.\n")
    rule = f"Under-{settings.min_count} rule"
    print(f"{'':<40}{rule:<16}Tenfence")
    for label, name in [("Studies that give away a small group", " leaks"),
                        ("Questions answered", " answered")]:
        print(f"{label:<40}{result['simple' + name]:<16,}{result['guard' + name]:,}")
    refused = answered - result["guard answered"]
    print(f"\nCost: Tenfence refuses {refused:,} of the {answered:,} questions that the simple rule "
          f"answers, {refused / answered:.0%}.")
    print(f"Time: {time.monotonic() - began:.0f} seconds")


if __name__ == "__main__":
    main()
