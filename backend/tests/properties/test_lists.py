"""Reading a list page by page shows every row once; a search finds what was typed."""

import ast
import asyncio
import json
import random
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import example, given, strategies as st

import app
from app.core.exceptions import NotFoundError, ValidationError
from app.core.predicates import build_predicate, like_matches, parse_predicate, quote_value, split_or, unquote_value
from app.services import admin_service, blog_service, calendar_service, item_service, outfit_service
from app.services.admin_gift_service import AdminGiftService
from tests.utils.fake_db import FakeDB

NO_ITEM_FILTER = dict.fromkeys(["category", "condition", "is_favorite", "brand", "color", "occasion_filter", "search"])
NO_OUTFIT_FILTER = {
    "effective_favorite": None,
    "effective_styles": [],
    "effective_seasons": [],
    "drafts_value": None,
    "tag_list": [],
    "search": None,
}


async def page_of(db, table, page, size):
    start = (page - 1) * size
    if table == "items":
        _, rows = await item_service.list_and_count_items(
            db,
            user_id="u1",
            effective_sort_by="usage_times_worn",
            effective_sort_order="desc",
            start=start,
            end=start + size - 1,
            **NO_ITEM_FILTER,
        )
        return rows.data
    if table == "outfits":
        rows, _, _ = await outfit_service.list_outfit_page(db, user_id="u1", page=page, page_size=size, **NO_OUTFIT_FILTER)
        return rows
    rows = await calendar_service.fetch_events_page(db, "u1", None, None, start, size)
    return rows.data[:size]


@given(
    table=st.sampled_from(["items", "outfits", "calendar_events"]),
    ranks=st.lists(st.integers(0, 2), min_size=1, max_size=9),
    size=st.integers(1, 4),
    seed=st.randoms(use_true_random=False),
)
def test_paging_shows_every_row_once(table, ranks, size, seed: random.Random):
    # Postgres promises no order among equal sort values, so each read sees another one.
    column = {"items": "usage_times_worn", "outfits": "created_at", "calendar_events": "start_time"}[table]
    rows = [{"id": f"row-{number}", "user_id": "u1", "is_deleted": False, column: rank} for number, rank in enumerate(ranks)]
    db = FakeDB()

    async def read_all():
        seen = []
        for page in range(1, len(rows) + 2):
            seed.shuffle(rows)
            db.rows[table] = list(rows)
            seen += [row["id"] for row in await page_of(db, table, page, size)]
        return seen

    assert sorted(asyncio.run(read_all())) == sorted(row["id"] for row in rows)


async def items(db, **filters):
    _, rows = await item_service.list_and_count_items(
        db,
        user_id="u1",
        effective_sort_by="name",
        effective_sort_order="asc",
        start=0,
        end=9,
        **{**NO_ITEM_FILTER, **filters},
    )
    return rows.data


async def item_picker(db, term):
    return (await item_service.search_items_by_term(db, user_id="u1", term=term, limit=9)).data


async def duplicate_check(db, term):
    request = SimpleNamespace(name=term, category="tops")
    return (await item_service.fetch_fallback_candidates(db, user_id="u1", request=request, limit=9)).data


async def outfits(db, term):
    filters = {**NO_OUTFIT_FILTER, "search": term}
    return (await outfit_service.list_outfit_page(db, user_id="u1", page=1, page_size=9, **filters))[0]


async def blog(db, term):
    return (await blog_service.fetch_published_posts_page(db, None, term, 0, 9)).data


async def admin_blog(db, term):
    page = await blog_service.fetch_admin_posts_page(
        db, published_only=False, category=None, search_term=term, status_filter=None, offset=0, page_size=9
    )
    return page.data


async def admin_gifts(db, term):
    none = dict.fromkeys(["source", "duration_months", "status", "created_from", "created_to"])
    return AdminGiftService._list_query(db, q=term, count=False, **none).execute().data


async def admin_iap(db, term):
    try:
        return [await admin_service.get_iap_transaction(db, term)]
    except NotFoundError:
        return []


def admin(read, name="q"):
    async def search(db, term):
        return (await read(db, **{name: term}))["items"]

    return search


def global_search(kind):
    async def search(db, term):
        return (await admin_service.search_all(db, term))[kind]

    return search


# Every search box: (table, a column it looks in, the read).
SEARCHES = [
    ("items", "name", lambda db, term: items(db, search=term)),
    ("items", "brand", lambda db, term: items(db, brand=term)),
    ("items", "notes", item_picker),
    ("items", "name", duplicate_check),
    ("outfits", "name", outfits),
    ("blog_posts", "title", blog),
    ("blog_posts", "author", admin_blog),
    ("users", "full_name", admin(admin_service.list_users)),
    ("support_tickets", "subject", admin(admin_service.list_feedback)),
    ("promo_codes", "code", admin(admin_service.list_promo_codes)),
    ("audit_events", "action", admin(admin_service.list_audit_events, "action")),
    ("gift_vouchers", "to_name", admin_gifts),
    ("user_ai_settings", "users.email", admin(admin_service.list_quota_usage)),
    ("promo_codes", "code", global_search("promo_codes")),
    ("users", "full_name", global_search("users")),
]
typed = st.text(alphabet="aA5%_\\ .,:;()\"'*\n", min_size=1, max_size=4)


@given(where=st.sampled_from(SEARCHES), name=typed, term=typed)
@example(where=SEARCHES[0], name="a55A", term="a*A")
def test_a_search_finds_the_names_that_contain_the_term(where, name, term):
    table, column, search = where
    row = {"id": "1", "user_id": "u1", "is_deleted": False, "is_published": True, "category": "tops"}
    embedded, _, field = column.rpartition(".")
    row |= {embedded: {field: name}} if embedded else {field: name}

    found = asyncio.run(search(FakeDB(rows={table: [row]}), term))

    # PostgREST has no way to write a literal "*" in a pattern; there it stands for any one character.
    wanted = re.escape(term).replace(r"\*", ".")
    assert bool(found) == bool(re.search(wanted, name, re.I | re.S))


def test_every_pattern_search_escapes_the_typed_text():
    unescaped = []
    for path in sorted(Path(app.__file__).parent.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in ("ilike", "like"):
                pattern = node.args[1]
                if getattr(getattr(pattern, "func", None), "id", "") not in ("contains_pattern", "escape_ilike_literal"):
                    unescaped.append(f"{path}:{node.lineno}")
            elif isinstance(node, ast.Constant) and re.search(r"\w\.i?like\.$", str(node.value)):
                unescaped.append(f"{path}:{node.lineno}")
    assert unescaped == []


@given(colors=st.lists(typed.filter(lambda text: "," not in text and text.strip()), min_size=2, max_size=3))
@example(colors=["blue (light)", 'a"b'])
def test_a_color_filter_looks_for_each_color_as_typed(colors):
    db = FakeDB(rows={"items": []})
    asyncio.run(items(db, color=",".join(colors)))

    expression = next(value for _table, op, _column, value in db.filters if op == "or")
    parts = [parse_predicate(part) for part in split_or(expression)]

    assert {(column, op) for column, op, _ in parts} == {("colors", "cs")}
    assert all(raw[0] == raw[-1] == '"' for _, _, raw in parts), "PostgREST ends a bare value at a parenthesis"
    assert [json.loads(unquote_value(raw)) for _, _, raw in parts] == [[color.strip().lower()] for color in colors]


@pytest.mark.parametrize("existing, free", [("AXB", True), ("a_b", False)])
def test_a_new_promo_code_is_refused_only_when_that_code_exists(existing, free):
    db = FakeDB(rows={"promo_codes": [{"id": "1", "code": existing}]})
    create = admin_service.create_promo_code(db, {"code": "A_B", "plan_type": "pro_monthly"})
    if free:
        assert asyncio.run(create)["code"] == "A_B"
    else:
        with pytest.raises(ValidationError, match="already exists"):
            asyncio.run(create)


@given(stored=typed, asked=typed)
def test_a_store_transaction_is_found_by_exactly_its_id(stored, asked):
    db = FakeDB(rows={"subscriptions": [{"id": "1", "billing_provider": "google", "google_order_id": stored}]})
    assert bool(asyncio.run(admin_iap(db, asked))) == (stored == asked)


@given(values=st.lists(typed, min_size=1, max_size=3))
def test_a_quoted_value_reads_back_as_it_was_typed(values):
    expression = ",".join(build_predicate("users.email", "eq", quote_value(value)) for value in values)

    parsed = [parse_predicate(part) for part in split_or(expression)]

    assert [(column, op, unquote_value(raw)) for column, op, raw in parsed] == [("users.email", "eq", v) for v in values]


@pytest.mark.parametrize(
    "pattern, value, matches",
    [
        ("%a%", "bab", True),
        ("a%b", "a-x-b", True),
        ("a*b", "a-x-b", True),
        ("a_b", "a-b", True),
        ("a_b", "a--b", False),
        (r"a\%b", "a%b", True),
        (r"a\%b", "a-b", False),
        (r"a\\%", "a\\b", True),
        ("a.b", "axb", False),
        ("%", "two\nlines", True),
    ],
)
def test_the_fake_database_reads_patterns_as_postgrest_does(pattern, value, matches):
    assert like_matches(pattern, value, ignore_case=False) is matches


def test_every_read_by_offset_sorts_by_a_unique_column_last():
    # Without it equal rows may swap between two pages: one is shown twice, another never.
    unique = {"id"}
    also_unique = {("admin_service.py", "user_id")}  # primary key of user_ai_settings
    backend = Path(app.__file__).resolve().parents[1]
    checked, wrong = 0, []
    for path in sorted([*backend.glob("app/**/*.py"), *backend.glob("scripts/*.py")]):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "range"):
                continue
            checked += 1
            order = node.func.value
            column = (
                order.args[0].value
                if isinstance(order, ast.Call)
                and isinstance(order.func, ast.Attribute)
                and order.func.attr == "order"
                and isinstance(order.args[0], ast.Constant)
                else None
            )
            if column not in unique and (path.name, column) not in also_unique:
                wrong.append(f"{path.relative_to(backend)}:{node.lineno}")
    assert checked > 20
    assert wrong == [], 'put .order("id") directly before .range()'
