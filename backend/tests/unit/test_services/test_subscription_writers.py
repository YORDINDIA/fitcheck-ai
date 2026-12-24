"""Syncs write a subscription row only if its ``updated_at`` is the one they read.

No trigger sets that column, so a writer that forgets it would be overwritten.
"""

import ast
from pathlib import Path

import app

BACKEND = Path(app.__file__).resolve().parents[1]


def _writers():
    """``(place, source of the payload)`` of every update of ``subscriptions``."""
    for path in [*BACKEND.glob("app/**/*.py"), *BACKEND.glob("scripts/**/*.py")]:
        source = path.read_text(encoding="utf-8")
        if '"subscriptions"' not in source:
            continue
        for function in ast.walk(ast.parse(source)):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for call in ast.walk(function):
                if (
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and call.func.attr == "update"
                    and ast.unparse(call.func.value).endswith(".table('subscriptions')")
                ):
                    payload = call.args[0]
                    # A payload built above the call is looked up in its function.
                    where = payload if isinstance(payload, ast.Dict) else function
                    yield f"{path.relative_to(BACKEND)}:{call.lineno}", ast.unparse(where)


def test_every_writer_of_subscriptions_sets_updated_at():
    writers = dict(_writers())

    assert len(writers) >= 9, sorted(writers)
    assert [place for place, payload in writers.items() if "'updated_at'" not in payload] == []
