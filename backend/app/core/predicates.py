"""Canonical PostgREST ``column.op.value`` predicate grammar.

Admin filters are passed to supabase-py's ``.or_()`` as one string of
comma-separated ``col.op.value`` predicates. Two sides of that boundary must
agree on the grammar:

* ``app/services/admin_service.py`` CONSTRUCTS the strings (``build_predicate``)
* ``tests/admin_test_utils.py`` EMULATES PostgREST row matching
  (``parse_predicate`` + ``evaluate_predicate``)

Keeping the grammar in one place means a qualified column
(``users.email.ilike.%x%``), a value that itself contains dots
(``google_order_id.eq.GPA.123``), or a parenthesised ``in`` list
(``role.in.(admin,ops)``) is parsed exactly the way it was built.

The grammar (mirrors PostgREST logical operators):

    predicate := column "." op "." value
    column    := segment ("." segment)*     # PostgREST refuses a dot inside or=():
                                            # use or_(..., reference_table=...)
    segment   := [A-Za-z0-9_]+
    op        := [a-z_]+
    value     := '"' anything, with " and \\ escaped by \\ '"' | anything without a
                 top-level comma

This module is pure (no I/O, no app imports) so both services and tests can
use it, and ``app/core`` is the one layer both may import (ARCHITECTURE.md).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

# column: one or more [A-Za-z0-9_]+ segments joined by dots (embedded
# resources like ``users.email``); op: lowercase letters/underscores; value:
# everything after the last ``.op.`` boundary (``.+`` is greedy on purpose,
# and a value must be non-empty — ``email.ilike.`` is malformed).
PREDICATE_RE = re.compile(
    r"^(?P<col>[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)"
    r"\.(?P<op>[a-z_]+)"
    r"\.(?P<val>.+)$",
    re.DOTALL,
)

_COLUMN_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_]+$")
_OP_RE = re.compile(r"^[a-z_]+$")

# Operators the emulation can evaluate against an in-memory row. Anything
# else parses fine but evaluates to False (a PostgREST feature we never use).
_EVALUATABLE_OPS = frozenset(
    {"eq", "neq", "gte", "lte", "gt", "lt", "ilike", "like", "in", "is"}
)


class PredicateError(ValueError):
    """Raised for a predicate that does not match the canonical grammar."""


def parse_predicate(predicate: str) -> Tuple[str, str, str]:
    """Split one ``col.op.value`` predicate into ``(column, op, value)``.

    Raises PredicateError when the predicate is not grammatically valid.
    """
    match = PREDICATE_RE.fullmatch(predicate.strip())
    if not match:
        raise PredicateError(f"malformed predicate: {predicate!r}")
    return match.group("col"), match.group("op"), match.group("val")


def build_predicate(column: str, op: str, value: Any) -> str:
    """Build a ``col.op.value`` predicate string from its parts.

    ``column`` and ``op`` are validated by round-tripping the built string
    through ``parse_predicate``: the grammar is the single source of truth,
    so a column that smuggles an operator (``email.ilike``) or a wildcard
    (``email%``) can never be emitted. ``value`` is free-form — dots are fine
    (``GPA.123``), but text that a user typed must go through ``quote_value``
    first: a comma or parenthesis in it would end the predicate.
    """
    column = column.strip()
    op = op.strip()
    if not column or not all(_COLUMN_SEGMENT_RE.fullmatch(seg) for seg in column.split(".")):
        raise PredicateError(f"invalid column in predicate: {column!r}")
    if not _OP_RE.fullmatch(op):
        raise PredicateError(f"invalid operator in predicate: {op!r}")
    built = f"{column}.{op}.{value}"
    parsed_col, parsed_op, _ = parse_predicate(built)
    if parsed_col != column or parsed_op != op:
        raise PredicateError(f"ambiguous predicate parts: {column!r}.{op!r}.{value!r}")
    return built


def quote_value(value: str) -> str:
    """Quote a value so that PostgREST reads every character of it literally."""
    return '"' + re.sub(r'(["\\])', r"\\\1", value) + '"'


def unquote_value(raw: str) -> str:
    """The value PostgREST reads from a quoted or a plain one."""
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        return re.sub(r"\\(.)", r"\1", raw[1:-1])
    return raw


def split_or(expression: str) -> List[str]:
    """Split an ``or_`` expression on commas outside parentheses and quotes."""
    parts: List[str] = []
    depth = 0
    current = ""
    # A quoted value is one token: whatever is inside does not split.
    for ch in re.findall(r'(?<=\.)"(?:\\.|[^"\\])*"|.', expression, re.DOTALL):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
            continue
        current += ch
    if current.strip():
        parts.append(current)
    return parts


def resolve_dotted(row: Dict[str, Any], column: str) -> Any:
    """Resolve a column path (embedded resources use dots: ``a.b.c``)."""
    value: Any = row
    for part in column.split("."):
        if isinstance(value, dict):
            value = value.get(part)
        else:
            return None
    return value


def _coerce_literal(raw: str) -> Any:
    """Parse PostgREST literal values used in filter expressions."""
    if raw == "true":
        return True
    if raw == "false":
        return False
    if raw in ("null", "NULL"):
        return None
    return raw


def like_matches(pattern: str, value: str, *, ignore_case: bool) -> bool:
    """LIKE as Postgres runs it behind PostgREST, which reads ``*`` as ``%``."""
    wildcards = {"%": ".*", "*": ".*", "_": "."}
    regex = "".join(
        wildcards.get(token) or re.escape(token[-1]) for token in re.findall(r"\\.|.", pattern, re.DOTALL)
    )
    return re.fullmatch(regex, value, re.DOTALL | (re.IGNORECASE if ignore_case else 0)) is not None


def evaluate_predicate(row: Dict[str, Any], predicate: str) -> bool:
    """Evaluate one ``col.op.value`` predicate against an in-memory row.

    This is the row-matching emulation of PostgREST used by the admin test
    fake; it shares ``parse_predicate`` with the service's construction side
    so the two cannot drift. Unknown operators evaluate to False; malformed
    predicates raise PredicateError (a loud failure in tests, never a silent
    mis-match).
    """
    column, op, raw = parse_predicate(predicate)
    if op not in _EVALUATABLE_OPS:
        return False
    raw = unquote_value(raw)
    value = resolve_dotted(row, column)

    if value is None and op != "is":
        # SQL: a comparison with NULL is unknown. In an ``or_`` list unknown
        # keeps a row no more than false does.
        return False
    if op == "eq":
        return value == _coerce_literal(raw)
    if op == "neq":
        return value != _coerce_literal(raw)
    if op == "is":
        # PostgREST `is.null` / `is.not.null` — used by the subscription
        # banked-credit claim's still-effectively-free guards.
        if raw == "null":
            return value is None
        if raw == "not.null":
            return value is not None
        return False
    if op == "gte":
        return str(value) >= raw
    if op == "lte":
        return str(value) <= raw
    if op == "gt":
        return str(value) > raw
    if op == "lt":
        return str(value) < raw
    if op in ("ilike", "like"):
        return like_matches(raw, str(value), ignore_case=op == "ilike")
    if op == "in":
        allowed = [item.strip() for item in raw.strip("()").split(",") if item.strip()]
        return str(value) in allowed or value in allowed
    # Unreachable: ops not in _EVALUATABLE_OPS return False above, and every
    # evaluatable op is handled by one of the ifs.
    return False  # pragma: no cover - all evaluatable ops handled above
