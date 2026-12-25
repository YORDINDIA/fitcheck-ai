"""The database columns, as the migrations define them."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, Iterator, Set, Tuple

import app

MIGRATIONS = Path(app.__file__).resolve().parents[1] / "db" / "supabase" / "migrations"

_NAME = r'(?:public\.)?"?(\w+)"?'
_COLUMN = re.compile(r'"?(\w+)"?\s+(\w+(?:\s*\([^)]*\))?(?:\s*\[\s*\])*)(.*)', re.S)
_NOT_A_COLUMN = {"constraint", "primary", "foreign", "unique", "check", "exclude", "like"}


def _until(sql: str, start: int, end: str) -> str:
    """The text from ``start`` to the first ``end`` outside parentheses and quotes."""
    depth, quoted = 0, False
    for at in range(start, len(sql)):
        char = sql[at]
        if char == "'":
            quoted = not quoted
        elif quoted:
            continue
        elif char == end and depth == 0:
            return sql[start:at]
        elif char in "()":
            depth += 1 if char == "(" else -1
    return sql[start:]


def _parts(text: str) -> Iterator[str]:
    """The comma-separated parts of a table body or of an ALTER TABLE."""
    start = 0
    while start < len(text):
        part = _until(text, start, ",")
        yield part.strip()
        start += len(part) + 1


def parse_columns(sources: Iterable[str]) -> Tuple[Dict[str, str], Set[str]]:
    """``({"table.column": TYPE}, {"table.column" that refuses NULL})``."""
    types: Dict[str, str] = {}
    not_null: Set[str] = set()

    def define(table: str, text: str) -> None:
        match = _COLUMN.match(text)
        if not match or match[1].lower() in _NOT_A_COLUMN:
            return
        column = f"{table}.{match[1]}"
        types[column] = re.sub(r"\s*\([^)]*\)|\s", "", match[2]).upper()
        if re.search(r"not\s+null|primary\s+key", match[3], re.I):
            not_null.add(column)

    def alter(table: str, action: str) -> None:
        if match := re.match(r"add\s+(?:column\s+)?(?:if\s+not\s+exists\s+)?(.*)", action, re.I | re.S):
            define(table, match[1])
        elif match := re.match(r'rename\s+(?:column\s+)?"?(\w+)"?\s+to\s+"?(\w+)"?', action, re.I):
            old, new = (f"{table}.{name}" for name in match.groups())
            if old in types:
                types[new] = types.pop(old)
            if old in not_null:
                not_null.remove(old)
                not_null.add(new)
        elif match := re.match(r'drop\s+(?:column\s+)?(?:if\s+exists\s+)?"?(\w+)', action, re.I):
            types.pop(f"{table}.{match[1]}", None)
            not_null.discard(f"{table}.{match[1]}")
        elif match := re.match(r'alter\s+(?:column\s+)?"?(\w+)"?\s+(set|drop)\s+not\s+null', action, re.I):
            (not_null.add if match[2].lower() == "set" else not_null.discard)(f"{table}.{match[1]}")

    for source in sources:
        sql = re.sub(r"--[^\n]*", "", source)
        for match in re.finditer(
            rf"(create)\s+table\s+(?:if\s+not\s+exists\s+)?{_NAME}\s*\("
            rf"|(?:alter)\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?{_NAME}\s",
            sql,
            re.I,
        ):
            if match[1]:
                for part in _parts(_until(sql, match.end(), ")")):
                    define(match[2], part)
            else:
                for action in _parts(_until(sql, match.end(), ";")):
                    alter(match[3], action)
    return types, not_null


@lru_cache(maxsize=1)
def _read() -> Tuple[Dict[str, str], Set[str]]:
    return parse_columns(path.read_text() for path in sorted(MIGRATIONS.glob("*.sql")))


def column_types() -> Dict[str, str]:
    """``{"table.column": TYPE}`` of every column that the migrations create."""
    return _read()[0]


def not_null_columns() -> Set[str]:
    """``{"table.column"}`` of every column that refuses NULL."""
    return _read()[1]
