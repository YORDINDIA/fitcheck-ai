"""A JSON null never reaches a column that refuses NULL.

Every update model is sent to its real route with each field null, on a
database that enforces the NOT NULL columns of the migrations. An update model
that is in neither table below fails the first test.
"""

import re
import uuid

import pytest
from pydantic import BaseModel

from app.api.v1.calendar import UpdateEventRequest
from app.api.v1.deps import get_active_user_id
from app.api.v1.items import UpdateItemCategoriesRequest
from app.db.connection import get_db
from app.models.admin import AdminFeedbackUpdate, AdminPromoCodeUpdate, AdminUserPatch
from app.models.blog import BlogPostUpdate
from app.models.gift import GiftUpdate
from app.models.item import ItemUpdate
from app.models.outfit import OutfitCollectionUpdate, OutfitUpdate
from app.models.social_import import SocialImportItemPatchRequest
from app.models.user import BodyProfileUpdate, UserPreferencesUpdate, UserSettingsUpdate, UserUpdate
from tests.factories.row_factories import NOW, body_profile_row, uuid5
from tests.utils.fake_db import FakeBuilder, FakeDB
from tests.utils.migrations import column_types, not_null_columns

USER_ID = uuid5("user")
ROW_ID = uuid5("row")
OTHER_ID = uuid5("other")

ROWS = {
    "users": {"id": USER_ID, "email": "a@example.com", "body_profile_id": ROW_ID, "is_active": True,
              "role": "user", "is_admin": False, "created_at": NOW},
    "items": {"id": ROW_ID, "name": "Tee", "category": "tops", "is_deleted": False},
    "outfits": {"id": ROW_ID, "name": "Monday", "item_ids": [uuid5("item")], "created_at": NOW, "updated_at": NOW},
    "outfit_collections": {"id": ROW_ID, "name": "Work", "is_favorite": True, "created_at": NOW},
    "body_profiles": body_profile_row(id=ROW_ID),
    "calendar_events": {"id": ROW_ID, "title": "Dinner", "start_time": "2026-12-24T18:00:00", "is_all_day": False,
                        "end_time": "2026-12-24T20:00:00", "event_type": "date"},
    "blog_posts": {"id": ROW_ID, "slug": "a-post", "title": "T", "excerpt": "E", "content": "C", "category": "Style",
                   "date": "2026-12-24", "read_time": "1 min", "emoji": "x", "keywords": ["k"], "author": "A",
                   "is_published": True, "created_at": NOW, "updated_at": NOW},
    "gift_vouchers": {"id": ROW_ID, "public_id": OTHER_ID, "purchaser_user_id": USER_ID, "source": "paid",
                      "duration_months": 1, "retail_value_cents": 2000, "from_name": "A", "to_name": "B",
                      "status": "issued", "payment_status": "paid", "token_version": 1, "artwork_version": 1,
                      "created_at": NOW, "updated_at": NOW},
    "promo_codes": {"id": ROW_ID, "code": "LAUNCH", "plan_type": "pro_monthly", "months": 2, "active": True},
    "support_tickets": {"id": ROW_ID, "status": "in_progress", "category": "bug_report", "subject": "S",
                        "description": "D"},
}
for table, row in ROWS.items():
    if table not in ("users", "blog_posts", "promo_codes", "gift_vouchers"):
        row["user_id"] = USER_ID

UPDATES = [
    ("users", UserUpdate, "PUT", "users/me"),
    ("users", AdminUserPatch, "PATCH", f"admin/users/{USER_ID}"),
    ("user_preferences", UserPreferencesUpdate, "PUT", "users/preferences"),
    ("user_settings", UserSettingsUpdate, "PUT", "users/settings"),
    ("items", ItemUpdate, "PUT", f"items/{ROW_ID}"),
    ("items", UpdateItemCategoriesRequest, "PUT", f"items/{ROW_ID}/categories"),
    ("outfits", OutfitUpdate, "PUT", f"outfits/{ROW_ID}"),
    ("outfit_collections", OutfitCollectionUpdate, "PUT", f"outfits/collections/{ROW_ID}"),
    ("body_profiles", BodyProfileUpdate, "PUT", f"users/body-profiles/{ROW_ID}"),
    ("body_profiles", BodyProfileUpdate, "PUT", "users/body-profile"),
    ("calendar_events", UpdateEventRequest, "PUT", f"calendar/events/{ROW_ID}"),
    ("blog_posts", BlogPostUpdate, "PUT", "blog/posts/a-post"),
    ("gift_vouchers", GiftUpdate, "PATCH", f"gifts/{ROW_ID}"),
    ("gift_vouchers", GiftUpdate, "PATCH", f"admin/gifts/{ROW_ID}"),
    ("promo_codes", AdminPromoCodeUpdate, "PATCH", f"admin/promo-codes/{ROW_ID}"),
    ("support_tickets", AdminFeedbackUpdate, "PATCH", f"admin/feedback/{ROW_ID}"),
]
NOT_A_ROW = {
    "AISettingsUpdate": "written field by field, a null is skipped",
    "SocialImportItemPatchRequest": "dumped without nulls",
    "UpdateCollectionOutfitsRequest": "a list of links, not columns",
}

CASES = [
    pytest.param(table, method, url, fields, id=f"{url.split('/' + ROW_ID)[0]}-{model.__name__}-{name}")
    for table, model, method, url in UPDATES
    for name, fields in [*((f, (f,)) for f in model.model_fields), ("all", tuple(model.model_fields))]
]


class NotNullDB(FakeDB):
    """Refuses a NULL where the migrations do, like Postgres (23502)."""

    def table(self, name):
        class Builder(FakeBuilder):
            def execute(self):
                payloads = self._payload if isinstance(self._payload, list) else [self._payload or {}]
                for column in {c for payload in payloads for c, value in payload.items() if value is None}:
                    if f"{name}.{column}" in not_null_columns():
                        raise RuntimeError(f'null value in column "{column}" violates not-null constraint')
                return super().execute()

        return Builder(self, name)


@pytest.fixture
def db(api_app, admin_user):
    fake = NotNullDB(rows={table: [dict(row)] for table, row in ROWS.items()})
    api_app.dependency_overrides[get_db] = lambda: fake
    api_app.dependency_overrides[get_active_user_id] = lambda: USER_ID
    admin_user["id"] = USER_ID
    return fake


def _subclasses(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _subclasses(sub)


def test_every_update_model_is_listed():
    found = {
        cls.__name__
        for cls in _subclasses(BaseModel)
        if cls.__module__.startswith("app.") and re.search("Update|Patch", cls.__name__)
    }
    assert SocialImportItemPatchRequest.__name__ in found
    assert found == {model.__name__ for _, model, _, _ in UPDATES} | NOT_A_ROW.keys()
    assert {table for table, *_ in UPDATES} <= {name.split(".")[0] for name in column_types()}


def test_the_migrations_were_understood():
    assert {"outfits.item_ids", "body_profiles.height_cm", "calendar_events.event_type", "items.is_deleted"} <= (
        not_null_columns()
    )
    assert not {"outfits.tags", "body_profiles.is_default", "items.is_favorite"} & not_null_columns()


@pytest.mark.parametrize("table, method, url, fields", CASES)
def test_a_null_never_reaches_a_column_that_refuses_it(table, method, url, fields, client, db):
    response = client.request(method, f"/api/v1/{url}", json=dict.fromkeys(fields))

    # 422 is a fine answer where nothing would change.
    assert response.status_code in (200, 422), response.text
    if response.status_code == 422:
        assert db.updates == []
    refusing = {name.split(".")[1] for name in not_null_columns() if name.startswith(f"{table}.")}
    before = ROWS.get(table, {})
    for column in set(fields) & refusing & before.keys():
        assert db.rows[table][0][column] == before[column], column


def test_a_null_in_a_required_field_leaves_the_others_to_be_saved(client, db):
    # What the "Set as default" button and the outfit form of installed apps send.
    profile = {**dict.fromkeys(BodyProfileUpdate.model_fields), "is_default": True}
    assert client.put(f"/api/v1/users/body-profiles/{ROW_ID}", json=profile).json()["data"]["is_default"] is True
    outfit = {**dict.fromkeys(OutfitUpdate.model_fields), "name": "Tuesday"}
    assert client.put(f"/api/v1/outfits/{ROW_ID}", json=outfit).json()["data"]["name"] == "Tuesday"


def test_the_first_profile_of_a_user_may_come_with_a_null_flag(client, db):
    db.rows["body_profiles"] = []
    body = {"name": "Me", "height_cm": 170, "weight_kg": 60, "body_shape": "oval", "skin_tone": "deep"}

    response = client.put("/api/v1/users/body-profile", json={**body, "is_default": None})

    assert response.status_code == 200
    assert response.json()["data"]["is_default"] is True


@pytest.mark.parametrize("url", [f"gifts/{ROW_ID}", f"admin/gifts/{ROW_ID}"])
def test_a_gift_edit_with_nothing_to_change_makes_no_new_artwork(url, client, db):
    assert client.patch(f"/api/v1/{url}", json={"from_name": None}).status_code == 422
    assert db.rows["gift_vouchers"][0]["artwork_version"] == 1


def test_a_null_clears_what_may_be_empty(client, db):
    db.rows["calendar_events"][0]["location"] = "Home"
    db.rows["outfit_collections"][0]["description"] = "x"

    client.put(f"/api/v1/calendar/events/{ROW_ID}", json={"location": None})
    client.put(f"/api/v1/outfits/collections/{ROW_ID}", json={"description": None})
    client.put("/api/v1/blog/posts/a-post", json={"keywords": None})

    assert db.rows["calendar_events"][0]["location"] is None
    assert db.rows["outfit_collections"][0]["description"] is None
    assert db.rows["blog_posts"][0]["keywords"] == []


def test_a_blog_post_that_already_holds_null_keywords_reads_as_none(client, db):
    db.rows["blog_posts"][0].update(keywords=None, author_title=None, featured_image_url=None)

    single = client.get("/api/v1/blog/posts/a-post").json()["data"]
    listed = client.get("/api/v1/blog/posts").json()["data"]["posts"][0]
    admin = client.get("/api/v1/blog/admin/posts").json()["data"]["posts"][0]
    updated = client.put("/api/v1/blog/posts/a-post", json={"title": "New"}).json()["data"]

    assert [post["keywords"] for post in (single, listed, admin, updated)] == [[]] * 4


def test_a_collection_that_already_holds_a_null_flag_reads_as_not_favourite(client, db):
    db.rows["outfit_collections"][0]["is_favorite"] = None

    listed = client.get("/api/v1/outfits/collections").json()["data"]["collections"][0]
    updated = client.put(f"/api/v1/outfits/collections/{ROW_ID}", json={"name": "Home"}).json()["data"]

    assert (listed["is_favorite"], updated["is_favorite"]) == (False, False)


@pytest.mark.parametrize(
    "method, url, table, body",
    [
        ("PUT", "blog/posts/a-post", "blog_posts", {"date": "2026-12-25"}),
        ("PATCH", f"admin/promo-codes/{ROW_ID}", "promo_codes", {"expires_at": "2027-01-01T00:00:00Z"}),
        ("PUT", f"items/{ROW_ID}", "items", {"purchase_date": "2026-12-25"}),
    ],
)
def test_a_date_is_stored_as_text(method, url, table, body, client, db):
    """The database double refuses what the real client cannot send, such as a date."""
    assert client.request(method, f"/api/v1/{url}", json=body).status_code == 200
    assert body.items() <= db.rows[table][0].items()


def test_a_blog_post_and_a_promo_code_with_a_date_can_be_created(client, db):
    db.insert_defaults = {"id": str(uuid.uuid4()), "created_at": NOW, "updated_at": NOW}
    post = {**ROWS["blog_posts"], "slug": "new", "created_at": None, "updated_at": None, "id": None}
    post = {key: value for key, value in post.items() if value is not None}
    code = {"code": "SUMMER", "plan_type": "pro_monthly", "months": 1, "expires_at": "2027-01-01T00:00:00Z"}

    assert client.post("/api/v1/blog/posts", json=post).status_code in (200, 201)
    assert client.post("/api/v1/admin/promo-codes", json=code).status_code == 201

    assert db.rows["blog_posts"][1]["date"] == post["date"]
    assert db.rows["promo_codes"][1]["expires_at"] == code["expires_at"]
