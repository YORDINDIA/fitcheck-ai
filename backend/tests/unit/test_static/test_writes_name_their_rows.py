"""Every update and delete says which rows it means.

PostgREST applies an ``update()`` or ``delete()`` without a filter to the whole
table. This walks the source, so a new call without one fails here.
"""

import ast
from pathlib import Path

import pytest

import app

BACKEND = Path(app.__file__).resolve().parents[1]
FILTERS = {"eq", "in_", "lt", "lte", "gt", "gte", "is_", "match"}
SOURCES = sorted([*(BACKEND / "app").rglob("*.py"), *(BACKEND / "scripts").glob("*.py")])


def table_writes(tree):
    """``(line, chained method names)`` of every ``.table(...).update/delete(...)``."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        source = node.func.value
        if node.func.attr not in {"update", "delete"}:
            continue
        if not (isinstance(source, ast.Call) and getattr(source.func, "attr", "") == "table"):
            continue
        chain, call = set(), node
        while isinstance(parents.get(call), ast.Attribute):
            method = parents[call]
            chain.add(method.attr)
            if not isinstance(parents.get(method), ast.Call):
                break
            call = parents[method]
        yield node.lineno, chain


def unscoped(source):
    return [line for line, chain in table_writes(ast.parse(source)) if not chain & FILTERS]


def test_every_table_write_has_a_row_filter():
    found = {str(path.relative_to(BACKEND)): unscoped(path.read_text()) for path in SOURCES}
    assert {path: lines for path, lines in found.items() if lines} == {}
    assert sum(len(list(table_writes(ast.parse(path.read_text())))) for path in SOURCES) > 80


@pytest.mark.parametrize(
    "code, wrong",
    [
        ("db.table('items').delete().execute()", True),
        ("run(db.table('items').update(row).execute)", True),
        ("db.table('items').delete().eq('id', item_id).execute()", False),
        ("run(db.table('items').update(row).in_('id', ids).execute)", False),
    ],
)
def test_the_check_sees_a_missing_filter(code, wrong):
    assert bool(unscoped(code)) is wrong
