"""What a request is allowed to cost: no blocking SDK call on the event loop,
no image URL signed for a row that is not returned, no row fetched to count."""

import asyncio
import threading
import time
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import Request
from hypothesis import given, settings
from hypothesis import strategies as st
from postgrest.exceptions import APIError as PostgrestAPIError

from app.api.v1 import auth as auth_module
from app.api.v1 import blog as blog_module
from app.api.v1 import recommendations as recs_module
from app.api.v1 import users as users_module
from app.core.security import TokenData
from app.models.user import UserPreferencesUpdate, UserSettingsUpdate, UserUpdate
from app.services.astrology_service import AstrologyService
from app.services.storage_service import StorageService
from tests.utils.fake_db import FakeBuilder, FakeDB

USER_ID = "11111111-1111-1111-1111-111111111111"
NOW = "2026-08-01T00:00:00+00:00"


# ---------------------------------------------------------------------------
# Blocking calls stay off the event loop
# ---------------------------------------------------------------------------


class _ThreadLog:
    """Records which blocking SDK calls ran on the event-loop thread."""

    def __init__(self):
        self.loop_thread = threading.get_ident()
        self.calls = []
        self.on_loop = []

    def note(self, name):
        self.calls.append(name)
        if threading.get_ident() == self.loop_thread:
            self.on_loop.append(name)


class _SdkNamespace:
    """Every method logs its thread and returns the configured response."""

    def __init__(self, log, responses):
        self._log = log
        self._responses = responses

    def __getattr__(self, name):
        if name not in self.__dict__.get("_responses", {}):
            raise AttributeError(name)

        def call(*_args, **_kwargs):
            self._log.note(name)
            return self._responses[name]

        return call


class _LoggedBuilder(FakeBuilder):
    def execute(self):
        self._db.log.note(f"{self._table}.execute")
        return super().execute()


class _LoggedDB(FakeDB):
    def __init__(self, log, **kwargs):
        super().__init__(**kwargs)
        self.log = log

    def table(self, name):
        return _LoggedBuilder(self, name)


def _user_row():
    return {
        "id": USER_ID,
        "email": "a@example.com",
        "full_name": "Ada",
        "is_active": True,
        "email_verified": True,
        "created_at": NOW,
        "updated_at": NOW,
    }


def _logged_db():
    log = _ThreadLog()
    db = _LoggedDB(
        log,
        rows={"users": [_user_row()]},
        insert_defaults={"last_updated": NOW, "created_at": NOW, "updated_at": NOW},
    )
    auth_user = SimpleNamespace(user=SimpleNamespace(user_metadata={"birth_place": "Pune"}, email="a@example.com"))
    db.auth = SimpleNamespace(
        admin=_SdkNamespace(log, {"get_user_by_id": auth_user, "update_user_by_id": None})
    )
    return db, log


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "route, kwargs",
    [
        (users_module.get_current_user, {}),
        (users_module.update_current_user, {"update_data": UserUpdate(birth_place="Pune")}),
        (users_module.get_user_preferences, {}),
        (users_module.update_user_preferences, {"update_data": UserPreferencesUpdate(favorite_colors=["red"])}),
        (users_module.get_user_settings, {}),
        (users_module.update_user_settings, {"update_data": UserSettingsUpdate(language="hi")}),
    ],
    ids=lambda value: getattr(value, "__name__", ""),
)
async def test_user_routes_never_block_the_event_loop(route, kwargs):
    db, log = _logged_db()

    await route(user_id=USER_ID, db=db, **kwargs)

    assert log.calls
    assert log.on_loop == []


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["register", "login", "reset_password", "oauth_sync"])
async def test_sign_in_routes_never_block_the_event_loop(route, monkeypatch):
    db, log = _logged_db()
    db.rows["users"] = [] if route == "oauth_sync" else db.rows["users"]
    monkeypatch.setattr(auth_module, "_schema_confirmed_ready", False)
    monkeypatch.setattr(auth_module.SupabaseDB, "get_service_client", staticmethod(lambda: db))
    user = SimpleNamespace(
        id=USER_ID, email="a@example.com", user_metadata={"full_name": "Ada"}, email_confirmed_at=NOW
    )
    signed_in = SimpleNamespace(user=user, session=SimpleNamespace(access_token="t", refresh_token="r"))
    responses = {"sign_up": signed_in, "sign_in_with_password": signed_in, "reset_password_for_email": None}
    anon = SimpleNamespace(auth=_SdkNamespace(log, responses))
    http = Request({"type": "http", "headers": [], "client": ("203.0.113.9", 1)})
    credentials = {"email": "a@example.com", "password": "Str0ng!Passw0rd"}

    if route == "register":
        expected = "sign_up"
        await auth_module.register(
            auth_module.RegisterRequest(**credentials, full_name="Ada"), http_request=http, anon_db=anon, db=db
        )
    elif route == "login":
        expected = "sign_in_with_password"
        await auth_module.login(auth_module.LoginRequest(**credentials), http_request=http, anon_db=anon, db=db)
    elif route == "reset_password":
        expected = "reset_password_for_email"
        await auth_module.reset_password(
            auth_module.ResetPasswordRequest(email="a@example.com"), http_request=http, anon_db=anon
        )
    else:
        expected = "get_user_by_id"
        token = TokenData(sub=USER_ID)
        token.email = "a@example.com"
        await auth_module.oauth_sync(request=None, db=db, token_data=token)

    assert expected in log.calls
    assert log.on_loop == []


@pytest.mark.asyncio
async def test_password_reset_routes_never_block_the_event_loop(monkeypatch):
    log = _ThreadLog()
    session = SimpleNamespace(session=SimpleNamespace(access_token="t"))
    anon = SimpleNamespace(
        auth=_SdkNamespace(
            log,
            {"set_session": session, "verify_otp": session, "update_user": None, "reset_password_for_email": None},
        )
    )
    anon.auth.admin = _SdkNamespace(log, {"sign_out": None})

    await auth_module.confirm_reset_password(
        auth_module.ConfirmResetRequest(access_token="a", refresh_token="r", new_password="Str0ng!Passw0rd"),
        anon_db=anon,
    )
    await auth_module.confirm_reset_password(
        auth_module.ConfirmResetRequest(token="otp", new_password="Str0ng!Passw0rd"), anon_db=anon
    )

    assert log.calls == ["set_session", "update_user", "sign_out", "verify_otp", "update_user", "sign_out"]
    assert log.on_loop == []


# ---------------------------------------------------------------------------
# Threads do not lose concurrent writes
# ---------------------------------------------------------------------------


class _SlowBuilder(FakeBuilder):
    """Holds each reply back, so concurrent requests overlap."""

    def execute(self):
        result = super().execute()
        time.sleep(0.03)
        return result


class _SlowDB(FakeDB):
    def table(self, name):
        return _SlowBuilder(self, name)


@pytest.mark.asyncio
async def test_first_concurrent_preference_and_setting_writes_all_survive():
    db = _SlowDB()
    common = {"user_id": USER_ID, "db": db}

    responses = await asyncio.gather(
        users_module.update_user_preferences(UserPreferencesUpdate(favorite_colors=["red"]), **common),
        users_module.update_user_preferences(UserPreferencesUpdate(preferred_styles=["boho"]), **common),
        users_module.update_user_settings(UserSettingsUpdate(dark_mode=True), **common),
        users_module.update_user_settings(UserSettingsUpdate(language="hi"), **common),
    )

    assert [response["message"] for response in responses] == ["Updated"] * 4
    preferences, settings_row = db.rows["user_preferences"][0], db.rows["user_settings"][0]
    assert (preferences["favorite_colors"], preferences["preferred_styles"]) == (["red"], ["boho"])
    assert (settings_row["dark_mode"], settings_row["language"]) == (True, "hi")
    assert settings_row["created_at"]


@pytest.mark.asyncio
async def test_settings_save_works_before_migration_065():
    """PostgREST answers PGRST204 when a write names a column it does not know."""

    class _Before065(FakeBuilder):
        def execute(self):
            if self._payload and "language_explicit" in self._payload:
                raise PostgrestAPIError({"code": "PGRST204", "message": "Could not find 'language_explicit'"})
            return super().execute()

    db = FakeDB(rows={"user_settings": [{"user_id": USER_ID, "timezone": "Asia/Kolkata", "created_at": NOW, "updated_at": NOW}]})
    db.table = lambda name: _Before065(db, name)

    response = await users_module.update_user_settings(UserSettingsUpdate(dark_mode=True), user_id=USER_ID, db=db)

    assert response["data"]["dark_mode"] is True
    assert response["data"]["timezone"] == "Asia/Kolkata"
    assert (len(db.updates), len(db.inserts)) == (1, 0), "an existing row costs one write"


@pytest.mark.asyncio
async def test_concurrent_birth_field_syncs_all_survive():
    stored = {"birth_date": "old", "birth_place": "old"}
    user_id = str(uuid.uuid4())  # the per-user lock belongs to one event loop

    def read(_user_id):
        snapshot = dict(stored)
        time.sleep(0.03)
        return SimpleNamespace(user=SimpleNamespace(user_metadata=snapshot))

    def write(_user_id, attributes):
        stored.update(attributes["user_metadata"])

    db = SimpleNamespace(auth=SimpleNamespace(admin=SimpleNamespace(get_user_by_id=read, update_user_by_id=write)))

    await asyncio.gather(
        users_module._sync_birth_fields_to_auth(db, user_id, {"birth_date": "new"}),
        users_module._sync_birth_fields_to_auth(db, user_id, {"birth_place": "new"}),
    )

    assert stored == {"birth_date": "new", "birth_place": "new"}


# ---------------------------------------------------------------------------
# Only returned rows are signed
# ---------------------------------------------------------------------------


class _PoolDB(FakeDB):
    """FakeDB with ``not_`` as a property, like the real client."""

    def table(self, name):
        builder = FakeBuilder(self, name)
        negated = builder._not
        cls = type("_Builder", (FakeBuilder,), {"not_": property(lambda self: negated)})
        builder.__class__ = cls
        return builder


CATEGORIES = ["tops", "bottoms", "shoes", "outerwear", "accessories"]


def _wardrobe(categories):
    return [
        {
            "id": f"item-{i}",
            "user_id": USER_ID,
            "name": f"Item {i}",
            "category": category,
            "colors": ["navy"] if i % 3 else ["red"],
            "condition": "clean",
            "is_deleted": False,
            "created_at": NOW,
            "item_images": [
                {"storage_path": f"users/{USER_ID}/items/{i}.jpg", "image_url": "https://stale/x", "is_primary": True}
            ],
        }
        for i, category in enumerate(categories)
    ]


@pytest.fixture
def signed(monkeypatch):
    keys = []

    async def sign(key):
        keys.append(key)
        return f"https://fresh/{key}"

    monkeypatch.setattr(StorageService, "get_public_url", staticmethod(sign))
    return keys


def _returned_urls(node):
    """Every image_url anywhere in a response body."""
    if isinstance(node, dict):
        own = [node["image_url"]] if node.get("image_url") else []
        return own + [url for value in node.values() for url in _returned_urls(value)]
    if isinstance(node, list):
        return [url for value in node for url in _returned_urls(value)]
    return []


async def _call(route, db):
    common = {"user_id": USER_ID, "db": db}
    if route == "match":
        return await recs_module.match_items(
            recs_module.MatchRequest(item_ids=["item-0", "item-1"]), category=None, limit=10, min_score=0, **common
        )
    if route == "complete-look":
        return await recs_module.complete_look(
            recs_module.CompleteLookRequest(start_item_id="item-0"), style=None, occasion=None, limit=5, **common
        )
    if route == "style":
        return await recs_module.style_analysis(item_id="item-0", **common)
    if route == "similar":
        return await recs_module.similar_items(item_id="item-0", category=None, limit=10, **common)
    return await recs_module.astrology_recommendations(
        target_date=None, mode="daily", limit_per_category=4, **common
    )


def _pool_db(monkeypatch, categories):
    monkeypatch.setattr(
        recs_module.AISettingsService, "reserve_usage", AsyncMock(return_value=False)
    )
    place = {"latitude": 19.07, "longitude": 72.87, "timezone": "Asia/Kolkata", "display_name": "Mumbai"}
    monkeypatch.setattr(AstrologyService, "_resolve_birth_place", AsyncMock(return_value=place))
    return _PoolDB(
        rows={
            "items": _wardrobe(categories),
            "users": [{"id": USER_ID, "birth_date": "1990-06-15", "birth_time": "08:00:00", "birth_place": "Mumbai"}],
            "user_settings": [{"user_id": USER_ID, "timezone": "Asia/Kolkata"}],
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["match", "complete-look", "style", "similar", "astrology"])
async def test_only_returned_images_are_signed(route, signed, monkeypatch):
    db = _pool_db(monkeypatch, [CATEGORIES[i % 5] for i in range(300)])

    result = await _call(route, db)

    urls = _returned_urls(result)
    assert all(url.startswith("https://fresh/") for url in urls)
    assert len(signed) == len(set(signed))
    assert {f"https://fresh/{key}" for key in signed} == set(urls)


@settings(max_examples=40, deadline=None)
@given(categories=st.lists(st.sampled_from(CATEGORIES), min_size=2, max_size=40))
@pytest.mark.asyncio
async def test_matches_are_ranked_and_all_signed_for_any_wardrobe(categories):
    keys = []

    async def sign(key):
        keys.append(key)
        return f"https://fresh/{key}"

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(StorageService, "get_public_url", staticmethod(sign))
        result = await _call("match", _pool_db(patch, categories))

    matches = result["data"]["matches"]
    scores = [match["score"] for match in matches]
    assert scores == sorted(scores, reverse=True)
    assert all(match["item"]["image_url"].startswith("https://fresh/") for match in matches)
    assert len(keys) == len({match["item"]["id"] for match in matches})


@pytest.mark.asyncio
async def test_capsule_resigns_rows_that_only_stored_a_url(signed):
    """Rows saved before 2026-08-09 have no storage_path; the owner's key is
    read from the stored URL, as on every other recommendation route."""
    row = _wardrobe(["tops"])[0]
    key = f"users/{USER_ID}/items/0123456789abcdef0123456789abcdef.jpg"
    row["item_images"][0].update(storage_path=None, image_url=f"https://s3.example/fitcheck/{key}?X-Amz-Expires=900")

    result = await recs_module.capsule_wardrobe(
        season=None, style=None, item_count=5, user_id=USER_ID, db=FakeDB(rows={"items": [row]})
    )

    assert signed == [key]
    assert _returned_urls(result) == [f"https://fresh/{key}"]


# ---------------------------------------------------------------------------
# Counting and weather
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_admin_blog_page_counts_without_fetching_every_post():
    rows_read = []

    class _CountingBuilder(FakeBuilder):
        def execute(self):
            result = super().execute()
            rows_read.append(len(result.data))
            return result

    class _CountingDB(FakeDB):
        def table(self, name):
            return _CountingBuilder(self, name)

    posts = [
        {
            "id": f"22222222-2222-2222-2222-{i:012d}",
            "slug": f"post-{i}",
            "title": "T",
            "excerpt": "E",
            "content": "C",
            "category": "Tips",
            "date": "2026-08-01",
            "read_time": "3 min",
            "emoji": "x",
            "keywords": [],
            "author": "A",
            "is_published": True,
            "created_at": NOW,
            "updated_at": NOW,
        }
        for i in range(120)
    ]

    result = await blog_module.list_all_posts(
        page=2,
        page_size=20,
        include_unpublished=True,
        category=None,
        search=None,
        post_status=None,
        user={"id": "admin", "role": "admin"},
        db=_CountingDB(rows={"blog_posts": posts}),
    )

    assert result["data"]["total"] == 120
    assert len(result["data"]["posts"]) == 20
    assert rows_read == [20]


@pytest.mark.asyncio
@pytest.mark.parametrize("temperature, celsius, layers", [(0, -17.8, 3), (0.0, -17.8, 3), (None, 21.1, 1)])
async def test_zero_fahrenheit_is_a_temperature_not_a_missing_value(monkeypatch, temperature, celsius, layers):
    service = Mock(get_weather=AsyncMock(return_value={"temperature": temperature}))
    monkeypatch.setattr(recs_module, "get_weather_service", lambda: service)

    data = (await recs_module.weather_recommendations(location="Fargo", user_id=USER_ID, db=FakeDB()))["data"]

    assert data["temperature"] == celsius
    assert data["suggested_layers"] == layers
