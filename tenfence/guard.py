"""Decides whether an answer, alone or mixed with earlier ones, points to a small group.

The example to remember, with made-up patients:
    women above 5.7 = 27,  men above 5.7 = 39,  everyone above 5.8 = 65
Any two of these look safe, but 27 + 39 - 65 = 1, which is one person between 5.7 and 5.8.

Rule 3, adds_up, looks for every such sum in six steps:
1. Write one row of 0s and 1s per question, with one column per patient.
2. Merge patients whose columns are identical, and remember how many each merged column holds.
3. Reduce the rows with exact fractions until each has a column where it has 1 and the others have 0.
4. If a row disappears, earlier answers already settle the new question, so refuse.
5. In those special columns a real group shows only 0 or 1, so each row is in the mix or out of it.
6. Try every in-or-out mix, and refuse if one is all 0s and 1s and holds 1 to 9 people.

It checks weighted sums only. Knowing that people come in whole numbers can still give a group
away, and test_a_known_limit_whole_people_can_still_give_a_group_away shows how.
"""

from dataclasses import dataclass
from fractions import Fraction
from math import lcm

import numpy as np


@dataclass(frozen=True)
class Finding:
    """Why an answer was refused, for the owner only."""

    rule: str  # "small_group", "near_repeat" or "adds_up"
    group_size: int  # 0 when earlier answers already settle the question
    mix: list[tuple[Fraction, int]]  # (weight, question number), where 0 is everyone


def check(
    everyone: frozenset, answered: list[frozenset], new: frozenset, min_count: int
) -> Finding | None:
    """Return the first rule that refuses the new set, or None if it is safe to answer."""
    groups = [everyone, *answered, new]
    # Work out all three rules every time, so an early exit doesn't make some refusals faster.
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
    """Rule 3: some mix of the answers is exactly one group that is too small."""
    # Steps 1 and 2.
    table = np.array([[person in group for person in groups[0]] for group in groups], dtype=int)
    columns, people = np.unique(table, axis=1, return_counts=True)
    width = len(people)

    # Step 3. The extra columns on the right record how much of each question a row holds.
    rows = np.hstack([columns, np.eye(len(groups), dtype=int)]) * Fraction(1)
    for i in range(len(rows)):
        filled = np.flatnonzero(rows[i, :width])
        if len(filled) == 0:  # step 4
            return Finding("adds_up", 0, as_mix(rows[i, width:]))
        special = filled[0]
        rows[i] /= rows[i, special]
        for j in range(len(rows)):
            if j != i and rows[j, special] != 0:
                rows[j] -= rows[j, special] * rows[i]

    # Whole numbers are faster than fractions, so from here on 1 is written as `one`.
    one = lcm(*(value.denominator for value in rows[:, :width].flat))
    whole = (rows[:, :width] * one).astype(np.int64)

    # Steps 5 and 6. Each row doubles the list of sizes: the mixes without it, then with it.
    sizes = np.zeros(1, dtype=np.int64)
    for size in whole @ people:
        sizes = np.concatenate([sizes, sizes + size])
    for number in np.flatnonzero((sizes > 0) & (sizes < min_count * one)):
        chosen = [i for i in range(len(rows)) if number >> i & 1]
        group = whole[chosen].sum(axis=0)
        if np.all((group == 0) | (group == one)):
            return Finding("adds_up", int(sizes[number]) // one, as_mix(rows[chosen, width:].sum(axis=0)))
    return None


def as_mix(weights) -> list[tuple[Fraction, int]]:
    """Pair each weight with its question number, and leave out questions with no weight."""
    return [(weight, number) for number, weight in enumerate(weights) if weight != 0]
