"""The fake database matches text patterns as Postgres and PostgREST do."""

import pytest

from tests.utils.fake_db import FakeDB

NAMES = ["50% off", "500 off", "a_b", "axb", "Blue tee", None]


def _found(negated, op, pattern):
    query = FakeDB(rows={"items": [{"name": name} for name in NAMES]}).table("items").select("*")
    query = getattr(query.not_ if negated else query, op)("name", pattern)
    return [row["name"] for row in query.execute().data]


@pytest.mark.parametrize(
    "op, pattern, expected",
    [
        ("ilike", "%", ["50% off", "500 off", "a_b", "axb", "Blue tee"]),
        ("ilike", "50%off", ["50% off", "500 off"]),
        ("ilike", "50*off", ["50% off", "500 off"]),
        ("ilike", r"50\%%", ["50% off"]),
        ("ilike", "a_b", ["a_b", "axb"]),
        ("ilike", r"a\_b", ["a_b"]),
        ("ilike", "blue", []),
        ("ilike", "blue%", ["Blue tee"]),
        ("like", "blue%", []),
    ],
)
def test_a_pattern_and_its_negation_split_the_rows_that_are_not_null(op, pattern, expected):
    assert _found(False, op, pattern) == expected
    assert _found(True, op, pattern) == [name for name in NAMES if name is not None and name not in expected]
