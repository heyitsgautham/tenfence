"""Decides whether an answer, alone or mixed with earlier ones, points to a small group.

Statistics calls this query auditing.

The example to remember, with made-up patients:
    women above 5.7 = 27,  men above 5.7 = 39,  everyone above 5.8 = 65
Any two of these look safe, but 27 + 39 - 65 = 1, which is one person between 5.7 and 5.8.

Rule 3, adds_up, looks for every such sum in six steps. Step 3 is reduce_rows, step 5 is list_mixes
and step 6 is keep_small_totals:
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
    rows, weights, special = reduce_rows(columns, people)  # step 3
    if len(special) < len(rows):  # step 4, where row number len(special) disappeared
        return Finding("adds_up", 0, as_mix(weights[len(special)]))

    # Whole numbers are faster than fractions, so from here on 1 is written as `one`.
    one = lcm(*(value.denominator for value in rows.flat))
    rows = rows * one
    largest = max(abs(value) for value in rows.flat) * people.sum() * min_count
    if largest >= 2**63:  # too large for 64 bits, which needs far more than 15 answers
        return Finding("too_many_mixes", 0, [])
    rows = rows.astype(np.int64)

    mixes = list_mixes(people[special], min_count)  # step 5
    if mixes is None:
        return Finding("too_many_mixes", 0, [])
    mixes = keep_small_totals(mixes, rows, people, one, min_count)  # step 6
    if len(mixes) == 0:
        return None
    return Finding("adds_up", int(mixes[0] @ rows @ people) // one, as_mix(mixes[0] @ weights))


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


def list_mixes(crowds: np.ndarray, min_count: int) -> np.ndarray | None:
    """Step 5: list every mix that counts too few people in the special columns, or None if too many.

    `crowds` holds the number of people in each row's special column.
    Each line of the result is one mix, and says how many times it uses each row.
    """
    mixes = np.zeros((1, len(crowds)), dtype=np.int16)  # start with one mix that uses no row
    counted = np.zeros(1, dtype=np.int64)  # people each mix counts in the special columns so far
    for row, crowd in enumerate(crowds):
        longer, sizes = [], []
        for times in range((min_count - 1) // crowd + 1):
            fits = counted + times * crowd < min_count
            more = mixes[fits]
            more[:, row] = times
            longer.append(more)
            sizes.append(counted[fits] + times * crowd)
        mixes, counted = np.concatenate(longer), np.concatenate(sizes)
        if len(mixes) > MOST_MIXES:  # only with a higher limit or more answers, so refuse to be safe
            return None
    return mixes


def keep_small_totals(
    mixes: np.ndarray, rows: np.ndarray, people: np.ndarray, one: int, min_count: int
) -> np.ndarray:
    """Step 6: keep the mixes with a small total that count everybody 0, 1, 2 or more times."""
    totals = mixes @ (rows @ people)
    mixes = mixes[(totals > 0) & (totals < min_count * one)]
    # Look at 10 columns at a time, because most mixes fail early.
    for start in range(0, len(people), 10):
        times = mixes @ rows[:, start:start + 10]  # how many times each mix counts these people
        mixes = mixes[np.all((times >= 0) & (times % one == 0), axis=1)]
    return mixes


def as_mix(weights) -> list[tuple[Fraction, int]]:
    """Pair each weight with its question number, and leave out questions with no weight."""
    return [(weight, number) for number, weight in enumerate(weights) if weight != 0]
