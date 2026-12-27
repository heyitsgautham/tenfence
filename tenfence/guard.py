"""Decides whether an answer, alone or mixed with earlier ones, points to a small group."""

from dataclasses import dataclass
from fractions import Fraction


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
    raise NotImplementedError
