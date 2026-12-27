"""The three refusal rules, plan section 5.12."""

import random
import time
from fractions import Fraction
from itertools import product

import numpy as np
import pytest

from tenfence.guard import check, near_repeat, small_group


def people(*parts):
    """Turn ranges such as (0, 27) into one group of people."""
    return frozenset(person for start, end in parts for person in range(start, end))


EVERYONE = people((0, 300))
WOMEN = people((0, 27))
MEN = people((27, 66))
ABOVE_5_8 = people((1, 66))  # everyone above 5.7 except person 0


def test_a_small_group_and_an_empty_group_are_refused():
    assert check(EVERYONE, [], people((0, 10)), 10) is None
    for size in (0, 1, 9):
        finding = check(EVERYONE, [], people((0, size)), 10)
        assert (finding.rule, finding.group_size) == ("small_group", size)


@pytest.mark.parametrize("different", [0, 1, 9])
def test_a_near_repeat_is_refused(different):
    # Swapping people in and out keeps the counts close, so compare the people and not the counts.
    for new in (people((0, 50 + different)), people((different, 50))):
        assert check(EVERYONE, [people((0, 50))], new, 10).rule == "near_repeat"


def test_leaving_a_few_people_out_of_everyone_is_refused():
    finding = check(EVERYONE, [], people((9, 300)), 10)
    assert (finding.rule, finding.group_size, finding.mix) == ("near_repeat", 9, [(1, 0), (-1, 1)])


@pytest.mark.parametrize("order", [(0, 1, 2), (1, 2, 0), (2, 0, 1)])
def test_27_plus_39_minus_65_passes_the_pair_rules_and_is_refused(order):
    first, second, third = ([WOMEN, MEN, ABOVE_5_8][i] for i in order)
    assert check(EVERYONE, [first], second, 10) is None
    groups = [EVERYONE, first, second, third]
    assert small_group(groups, 10) is None and near_repeat(groups, 10) is None

    finding = check(EVERYONE, [first, second], third, 10)
    assert (finding.rule, finding.group_size) == ("adds_up", 1)
    size = [300, len(first), len(second), len(third)]
    assert sum(weight * size[number] for weight, number in finding.mix) == 1


def test_a_question_that_earlier_answers_settle_is_refused():
    finding = check(EVERYONE, [people((0, 140))], people((140, 300)), 10)
    assert (finding.rule, finding.group_size) == ("adds_up", 0)
    assert sorted(number for _, number in finding.mix) == [0, 1, 2]


def test_half_weights_are_found():
    x, y, small = people((0, 20)), people((20, 40)), people((40, 45))
    answered = [x | y, x | small]
    assert check(EVERYONE, answered[:1], answered[1], 10) is None
    # (x and small) + (y and small) - (x and y) is small counted twice, so half of it is small.
    finding = check(EVERYONE, answered, y | small, 10)
    assert (finding.rule, finding.group_size) == ("adds_up", 5)
    assert finding.mix == [(Fraction(-1, 2), 1), (Fraction(1, 2), 2), (Fraction(1, 2), 3)]


def leaks(crowds, answers, limit):
    """The slow check: can any weights on these answers rebuild any group under the limit?

    It tries every group one by one, and shares no code or method with guard.py.
    For each group it asks for the best weights there are, and looks at how far off they land.
    """
    groups = np.array(list(product([0, 1], repeat=len(crowds))))
    size = groups @ crowds
    targets = groups[(size > 0) & (size < limit)].T
    answers = np.array(answers, dtype=float).T
    weights = np.linalg.lstsq(answers, targets, rcond=None)[0]
    return bool(np.any(np.all(np.abs(answers @ weights - targets) < 1e-6, axis=0)))


def settled(answers, new):
    """Can the earlier answers rebuild the new one?"""
    answers = np.array(answers, dtype=float).T
    weights = np.linalg.lstsq(answers, np.array(new, dtype=float), rcond=None)[0]
    return bool(np.all(np.abs(answers @ weights - new) < 1e-6))


@pytest.mark.parametrize("seed", range(300))
def test_random_sessions_agree_with_the_slow_checker(seed):
    rng = random.Random(seed)
    # Half the sessions have 12 single people and a limit of 3, so every group is tried.
    # The rest have 12 crowds of up to 25 people, who always answer alike, and a limit of 10.
    single = seed % 2 == 0
    crowds = [1] * 12 if single else [rng.randint(1, 25) for _ in range(12)]
    limit = 3 if single else 10
    members, total = [], 0
    for size in crowds:
        members.append(range(total, total + size))
        total += size

    def as_people(row):
        return frozenset(person for crowd, inside in zip(members, row) if inside for person in crowd)

    everyone = [1] * 12
    answered = []
    for _ in range(14):
        new = [int(rng.random() < 0.5) for _ in crowds]
        finding = check(as_people(everyone), [as_people(row) for row in answered], as_people(new), limit)
        rows = [everyone, *answered]
        too_close = any(sum(size for size, a, b in zip(crowds, row, new) if a != b) < limit for row in rows)
        too_small = sum(size for size, inside in zip(crowds, new) if inside) < limit
        expected = too_small or too_close or settled(rows, new) or leaks(crowds, [*rows, new], limit)
        assert (finding is not None) == expected
        if finding and finding.rule == "adds_up":
            # The sum shown to the owner must really be one group of that size, or nobody.
            total_per_crowd = [sum(weight * [*rows, new][number][i] for weight, number in finding.mix)
                               for i in range(12)]
            assert set(total_per_crowd) <= {0, 1}
            assert sum(size * inside for size, inside in zip(crowds, total_per_crowd)) == finding.group_size
        if finding is None:
            answered.append(new)


def test_a_known_limit_whole_people_can_still_give_a_group_away():
    """The guard checks weighted sums only, so this is a leak we admit and do not stop.

    22 have A, 27 have B, 31 have C, and 77 have at least one of the three.
    22 + 27 + 31 - 77 = 3, which is everyone with exactly two, plus twice everyone with all three.
    So it is 3 and 0, or 1 and 1. The guard would refuse 3 and 0, so an answer means 1 and 1.
    """
    def replies(two, three):
        a, b, c = people((0, 20)), people((20, 45)), people((45, 75))
        exactly_two = people((75, 75 + two))  # these have A and B
        all_three = people((78, 78 + three))
        answered = []
        for group in (a | exactly_two | all_three, b | exactly_two | all_three, c | all_three):
            assert check(EVERYONE, answered, group, 10) is None
            answered.append(group)
        return check(EVERYONE, answered, a | b | c | exactly_two | all_three, 10)

    assert replies(two=3, three=0).group_size == 3
    assert replies(two=1, three=1) is None


def test_a_full_study_on_the_real_number_of_patients_is_quick():
    rng = random.Random(1)
    everyone = people((0, 3539))
    groups = [frozenset(p for p in everyone if rng.random() < 0.5) for _ in range(15)]
    began = time.perf_counter()
    check(everyone, groups[:-1], groups[-1], 10)
    assert time.perf_counter() - began < 10  # about 0.3 seconds on a laptop
