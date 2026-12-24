import pytest
from postgrest.exceptions import APIError

from app.utils.db import is_unique_violation
from tests.utils.fake_db import PGRSTDuplicateError


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (PGRSTDuplicateError("subscriptions", ("user_id",)), True),
        (APIError({"code": "23505", "message": "conflict"}), True),
        (RuntimeError("duplicate key value violates unique constraint"), True),
        (APIError({"code": "23503", "message": "violates foreign key"}), False),
        (APIError({"code": "PGRST204", "message": "no column 'unique_code'"}), False),
        (RuntimeError("could not generate a unique request id"), False),
        (RuntimeError("duplicate request header"), False),
        (RuntimeError(""), False),
    ],
)
def test_only_unique_constraint_errors_count(error, expected):
    assert is_unique_violation(error) is expected
