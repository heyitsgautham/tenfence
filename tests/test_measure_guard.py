"""The checker that measures the guard, and one small measurement."""

import random
from itertools import combinations

import numpy as np
from conftest import AS_OF

from measure_guard import find_leak, measure
from tenfence.build import build
from tenfence.madeup import random_people
from tenfence.store import open_store


def slow_leak(answers, min_count):
    """Try every small group, and see if it adds nothing new to the answers."""
    people = sorted(answers[0])
    rows = [[person in answer for person in people] for answer in answers]
    rank = np.linalg.matrix_rank(np.array(rows, dtype=float))
    return any(
        np.linalg.matrix_rank(np.array([*rows, [p in group for p in people]], dtype=float)) == rank
        for size in range(1, min_count) for group in combinations(people, size))


def test_the_checker_agrees_with_trying_every_group():
    rng, results = random.Random(1), []
    for _ in range(150):
        people = frozenset(range(9))
        answers = [people] + [frozenset(rng.sample(range(9), rng.randrange(3, 9)))
                              for _ in range(rng.randrange(1, 6))]
        leak = find_leak(answers, 3)
        assert bool(leak) == slow_leak(answers, 3)
        if leak:
            weights, group = leak
            for person in people:  # the weights give 1 to the group and 0 to everybody else
                total = sum(w for w, answer in zip(weights, answers) if person in answer)
                assert total == (person in group)
        results.append(bool(leak))
    assert 30 < sum(results) < 120  # both outcomes came up often


def test_the_guard_leaves_no_leak_in_a_small_measurement(tmp_path, settings):
    random_people(tmp_path, 1, 400)
    build(tmp_path, tmp_path / "out", tmp_path / "key", AS_OF, True, settings)
    with open_store(tmp_path / "out", settings) as con:
        result = measure(con, settings.min_count, studies=5)
    assert result["questions"] == 75
    assert result["guard answered"] <= result["simple answered"]
    assert result["guard leaks"] == 0
