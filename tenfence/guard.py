"""Decides whether an answer, alone or mixed with earlier ones, points to a small group.

Statistics calls this query auditing.

The example to remember, with made-up patients:
    women above 5.7 = 27,  men above 5.7 = 39,  everyone above 5.8 = 65
Any two of these look safe, but 27 + 39 - 65 = 1, which is one person between 5.7 and 5.8.

Rule 3, adds_up, looks for every such sum in six steps:
1. Write one row of 0s and 1s per question, with one column per patient.
2. Merge patients whose columns are identical, and remember how many people each column holds.
3. Reduce the rows with exact fractions until each has a special column, where it has 1 and the
   other rows have 0.
4. If a row disappears, earlier answers already settle the new question, so refuse.
5. A mix of the rows counts the people in a row's special column as many times as it uses that row.
   So list every way to use the rows that counts fewer than 10 in the special columns.
6. Refuse if one of them counts nobody a negative or a broken number of times, and totals 1 to 9.

Covered: every sum that counts each person 0, 1, 2 or more times and totals under 10.
Not covered: ranges, what a person already knows, and what refusals give away. A total of 10 or more
can also cover fewer than 10 people, because it may count the same person many times.
"""

from dataclasses import dataclass
from fractions import Fraction
from math import lcm

import numpy as np

MOST_MIXES = 2_100_000  # a full study of 15 answers has at most 2,042,975 mixes at a limit of 10


@dataclass(frozen=True)
class Finding:
    """Why an answer was refused, for the owner only."""

    rule: str  # "small_group", "near_repeat", "adds_up" or "too_many_mixes"
    total: int  # what is left over, or 0 when earlier answers already settle the question
    mix: list[tuple[Fraction, int]]  # (weight, question number), where 0 is everyone


def check(
    everyone: frozenset, answered: list[frozenset], new: frozenset, min_count: int
) -> Finding | None:
    """Return the first rule that refuses the new set, or None if it is safe to answer."""
    groups = [everyone, *answered, new]
    # Work out all three rules every time, so the time says less about which one fired.
    # Rule 3 can still stop early, so the web API also evens out its reply times.
    findings = [rule(groups, min_count) for rule in (small_group, near_repeat, adds_up)]
    return next((finding for finding in findings if finding), None)


def small_group(groups: list[frozenset], min_count: int) -> Finding | None:
    """Rule 1: the new group itself is too small."""
    size = len(groups[-1])
    return Finding("small_group", size, [(Fraction(1), len(groups) - 1)]) if size < min_count else None


def near_repeat(groups: list[frozenset], min_count: int) -> Finding | None:
    """Rule 2: too few people differ between the new group and an earlier one."""
    *earlier, new = groups
    for number, group in enumerate(earlier):
        size = len(group ^ new)  # the people in exactly one of the two groups
        if size < min_count:
            return Finding("near_repeat", size, [(Fraction(1), number), (Fraction(-1), len(earlier))])
    return None


def adds_up(groups: list[frozenset], min_count: int) -> Finding | None:
    """Rule 3: some mix of the answers leaves a total that is too small."""
    # Steps 1 and 2.
    table = np.array([[person in group for person in groups[0]] for group in groups], dtype=int)
    columns, people = np.unique(table, axis=1, return_counts=True)
    rows, weights, special = reduce_rows(columns, people)
    if len(special) < len(rows):  # step 4, where row number len(special) disappeared
        return Finding("adds_up", 0, as_mix(weights[len(special)]))

    # Whole numbers are faster than fractions, so from here on 1 is written as `one`.
    one = lcm(*(value.denominator for value in rows.flat))
    rows = rows * one
    largest = max(abs(value) for value in rows.flat) * people.sum() * min_count
    if largest >= 2**63:  # too large for 64 bits, which needs far more than 15 answers
        return Finding("too_many_mixes", 0, [])
    rows = rows.astype(np.int64)

    # Step 5. Each line of `uses` says how many times that mix uses each row.
    uses = np.zeros((1, len(rows)), dtype=np.int16)
    counted = np.zeros(1, dtype=np.int64)  # people counted in the special columns
    for row, crowd in enumerate(people[special]):
        longer, sizes = [], []
        for times in range((min_count - 1) // crowd + 1):
            fits = counted + times * crowd < min_count
            more = uses[fits]
            more[:, row] = times
            longer.append(more)
            sizes.append(counted[fits] + times * crowd)
        uses, counted = np.concatenate(longer), np.concatenate(sizes)
        if len(uses) > MOST_MIXES:  # only with a higher limit or more answers, so refuse to be safe
            return Finding("too_many_mixes", 0, [])

    # Step 6. Look at 10 columns at a time, because most mixes fail early.
    totals = uses @ (rows @ people)
    uses = uses[(totals > 0) & (totals < min_count * one)]
    for start in range(0, len(people), 10):
        mixes = uses @ rows[:, start:start + 10]
        uses = uses[np.all((mixes >= 0) & (mixes % one == 0), axis=1)]
    if len(uses) == 0:
        return None
    return Finding("adds_up", int(uses[0] @ rows @ people) // one, as_mix(uses[0] @ weights))


def reduce_rows(columns: np.ndarray, people: np.ndarray) -> tuple[np.ndarray, np.ndarray, list[int]]:
    """Step 3: return the reduced rows, how much of each question they hold, and their special columns."""
    rows = columns * Fraction(1)  # turns every number into an exact fraction
    weights = np.eye(len(rows), dtype=int) * Fraction(1)
    special = []
    for i in range(len(rows)):
        filled = np.flatnonzero(rows[i])
        if len(filled) == 0:
            break
        # Any filled column works. The one with the most people leaves the fewest mixes to try.
        column = filled[np.argmax(people[filled])]
        special.append(column)
        share = rows[i, column]
        rows[i], weights[i] = rows[i] / share, weights[i] / share
        for j in range(len(rows)):
            share = rows[j, column]
            if j != i and share != 0:
                rows[j], weights[j] = rows[j] - share * rows[i], weights[j] - share * weights[i]
    return rows, weights, special


def as_mix(weights) -> list[tuple[Fraction, int]]:
    """Pair each weight with its question number, and leave out questions with no weight."""
    return [(weight, number) for number, weight in enumerate(weights) if weight != 0]
