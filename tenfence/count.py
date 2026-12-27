"""Turns a question into the set of patients who match it."""

from tenfence.question import Question


def everyone(con, schema: str = "main") -> frozenset[str]:
    """Return the made-up ID of every patient."""
    raise NotImplementedError


def patients(con, question: Question, schema: str = "main") -> frozenset[str]:
    """Return the made-up IDs of the patients who match the question."""
    raise NotImplementedError
