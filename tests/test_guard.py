"""The three refusal rules."""

import random
import time
from fractions import Fraction

import numpy as np
import pytest

from tenfence.guard import check, keep_small_totals, list_mixes, near_repeat, small_group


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
        assert (finding.rule, finding.total) == ("small_group", size)


@pytest.mark.parametrize("different", [0, 1, 9])
def test_a_near_repeat_is_refused(different):
    # Swapping people in and out keeps the counts close, so compare the people and not the counts.
    for new in (people((0, 50 + different)), people((different, 50))):
        assert check(EVERYONE, [people((0, 50))], new, 10).rule == "near_repeat"


def test_leaving_a_few_people_out_of_everyone_is_refused():
    finding = check(EVERYONE, [], people((9, 300)), 10)
    assert (finding.rule, finding.total, finding.mix) == ("near_repeat", 9, [(1, 0), (-1, 1)])


@pytest.mark.parametrize("order", [(0, 1, 2), (1, 2, 0), (2, 0, 1)])
def test_27_plus_39_minus_65_passes_the_pair_rules_and_is_refused(order):
    first, second, third = ([WOMEN, MEN, ABOVE_5_8][i] for i in order)
    assert check(EVERYONE, [first], second, 10) is None
    groups = [EVERYONE, first, second, third]
    assert small_group(groups, 10) is None and near_repeat(groups, 10) is None

    finding = check(EVERYONE, [first, second], third, 10)
    assert (finding.rule, finding.total) == ("adds_up", 1)
    size = [300, len(first), len(second), len(third)]
    assert sum(weight * size[number] for weight, number in finding.mix) == 1


def test_a_question_that_earlier_answers_settle_is_refused():
    finding = check(EVERYONE, [people((0, 140))], people((140, 300)), 10)
    assert (finding.rule, finding.total) == ("adds_up", 0)
    assert sorted(number for _, number in finding.mix) == [0, 1, 2]


def test_half_weights_are_found():
    x, y, small = people((0, 20)), people((20, 40)), people((40, 45))
    answered = [x | y, x | small]
    assert check(EVERYONE, answered[:1], answered[1], 10) is None
    # (x and small) + (y and small) - (x and y) is small counted twice, so half of it is small.
    finding = check(EVERYONE, answered, y | small, 10)
    assert (finding.rule, finding.total) == ("adds_up", 5)
    assert finding.mix == [(Fraction(-1, 2), 1), (Fraction(1, 2), 2), (Fraction(1, 2), 3)]


def test_step_5_lists_every_mix_under_the_limit():
    # The special columns hold 1 and 2 people, so a mix may count at most 3 of them.
    mixes = list_mixes(np.array([1, 2]), 4)
    assert sorted(mixes.tolist()) == [[0, 0], [0, 1], [1, 0], [1, 1], [2, 0], [3, 0]]


def test_step_6_keeps_small_totals_that_count_nobody_a_negative_or_broken_number_of_times():
    # Here 1 is written as 2, so the last column holds -1 and a half. All columns hold 1 person.
    rows, people = np.array([[2, 0, -2], [0, 2, 1]]), np.array([1, 1, 1])
    mixes = np.array([[0, 0], [1, 0], [0, 1], [1, 2], [0, 2], [1, 4]])
    # [0, 0] totals 0, [1, 0] has a negative, [0, 1] has a half, and [1, 4] totals 6.
    assert keep_small_totals(mixes, rows, people, 2, 6).tolist() == [[1, 2], [0, 2]]


def ways_to_count(crowds, under):
    """List every way to count each crowd 0, 1, 2 or more times with a total under the limit."""
    if not crowds:
        return [[]]
    return [[times, *rest] for times in range((under - 1) // crowds[0] + 1)
            for rest in ways_to_count(crowds[1:], under - times * crowds[0])]


def leaks(crowds, answers, limit):
    """The slow check: can any weights on these answers rebuild a count under the limit?

    It tries every such count one by one, and shares no code or method with guard.py.
    For each one it asks for the best weights there are, and looks at how far off they land.
    """
    ways = [way for way in ways_to_count(crowds, limit) if any(way)]
    if not ways:  # every crowd is too big
        return False
    targets = np.array(ways).T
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
    # Half the sessions have 12 single people and a limit of 4, so every way to count them is tried.
    # The rest have 12 crowds of up to 25 people, who always answer alike, and a limit of 10.
    single = seed % 2 == 0
    crowds = [1] * 12 if single else [rng.randint(1, 25) for _ in range(12)]
    limit = 4 if single else 10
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
            # The sum shown to the owner must count nobody below zero and give that total.
            total_per_crowd = [sum(weight * [*rows, new][number][i] for weight, number in finding.mix)
                               for i in range(12)]
            assert all(times >= 0 and times == int(times) for times in total_per_crowd)
            assert sum(size * inside for size, inside in zip(crowds, total_per_crowd)) == finding.total
        if finding is None:
            answered.append(new)


@pytest.mark.parametrize("two, three, total", [(3, 0, 3), (1, 1, 3), (2, 1, 4), (7, 1, 9), (8, 1, None)])
def test_people_counted_twice_do_not_hide_a_small_total(two, three, total):
    """Three conditions asked one by one, and then "any of the three".

    The three counts minus the last one is everyone with two conditions, plus twice everyone with
    all three. If only a total of people counted once were refused, then 3 and 0 would be refused
    and 1 and 1 would not, so the answer itself would prove that one person has all three.
    """
    a, b, c = people((0, 20)), people((20, 45)), people((45, 75))
    exactly_two = people((75, 75 + two))  # these have A and B
    all_three = people((85, 85 + three))
    answered = [a | exactly_two | all_three, b | exactly_two | all_three, c | all_three]
    for number, group in enumerate(answered):
        assert check(EVERYONE, answered[:number], group, 10) is None
    finding = check(EVERYONE, answered, a | b | c | exactly_two | all_three, 10)
    assert (finding and finding.total) == total


def test_a_person_counted_three_times_is_found():
    # Four conditions, where 1 person has all of them, so the sum counts that person 3 times.
    alone = [people((20 * i, 20 * i + 20)) for i in range(4)]
    answered = [group | people((80, 81)) for group in alone]
    finding = check(EVERYONE, answered, people((0, 81)), 10)
    # The guard may show the same person counted once, by using a third of each question.
    assert finding.rule == "adds_up" and finding.total in (1, 3)


def test_a_known_limit_refusals_and_a_total_can_give_two_groups_away():
    """The guard does not stop this. It is written down as a limit.

    Two refusals say that each group is under 10. A total of 18 then means 9 and 9.
    """
    women, men = people((0, 9)), people((9, 18))
    assert check(EVERYONE, [], women, 10) and check(EVERYONE, [], men, 10)
    assert check(EVERYONE, [], women | men, 10) is None


def test_a_known_limit_a_total_of_10_can_cover_2_people():
    """The guard does not stop this. It is written down as a limit.

    Person 200 has all eight conditions and person 201 has four. The eight counts minus "any of the
    eight" count them 7 and 3 more times, so the total is 10.
    """
    conditions = [people((20 * i, 20 * i + 20)) | people((200, 202 if i < 4 else 201)) for i in range(8)]
    groups = [*conditions, frozenset().union(*conditions)]
    for number, group in enumerate(groups):
        assert check(EVERYONE, groups[:number], group, 10) is None
    assert sum(map(len, conditions)) - len(groups[-1]) == 10


def test_more_mixes_than_we_can_try_are_refused(monkeypatch):
    groups = [people((0, 100)), people((50, 150))]
    assert check(EVERYONE, groups, people((25, 125)), 10) is None
    monkeypatch.setattr("tenfence.guard.MOST_MIXES", 0)
    assert check(EVERYONE, groups, people((25, 125)), 10).rule == "too_many_mixes"


@pytest.mark.parametrize("questions", [50, 70])
def test_numbers_too_large_for_64_bits_are_refused(questions):
    # Only a much higher max_answers gets here. More questions need fractions with larger numbers.
    rng = random.Random(1)
    crowds = [range(start, start + 20) for start in range(0, 20 * 110, 20)]
    groups = [frozenset(p for crowd in crowds if rng.random() < 0.5 for p in crowd) for _ in range(questions)]
    finding = check(frozenset(range(20 * 110)), groups[:-1], groups[-1], 10)
    assert finding and finding.rule == "too_many_mixes"


def test_a_full_study_on_the_real_number_of_patients_is_quick():
    rng = random.Random(1)
    everyone = people((0, 3539))
    groups = [frozenset(p for p in everyone if rng.random() < 0.5) for _ in range(15)]
    began = time.perf_counter()
    check(everyone, groups[:-1], groups[-1], 10)
    assert time.perf_counter() - began < 10  # about 0.6 seconds on a laptop
