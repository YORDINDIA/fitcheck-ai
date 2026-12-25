"""What an explicit JSON null does to an item or an outfit, over HTTP.

Installed mobile builds send every field of their edit form, so the bodies
below are what their generated ``toJson`` produces.
"""

from unittest.mock import AsyncMock

import pytest

from app.api.v1.deps import get_active_user_id
from app.api.v1.recommendations import _prepare_item_for_response
from app.models.item import ItemBase, ItemUpdate
from app.models.outfit import OutfitUpdate
from app.services.ai_settings_service import AISettingsService
from tests.factories.row_factories import NOW, uuid5

USER_ID = uuid5("user")
ITEM_ID = uuid5("item")
OUTFIT_ID = uuid5("outfit")
LISTS = ("colors", "materials", "seasonal_tags", "occasion_tags")
ITEM_LISTS = (*LISTS, "tags")
OUTFIT_FLAGS = ("is_favorite", "is_draft", "is_public")


@pytest.fixture(autouse=True)
def _signed_in(api_app, monkeypatch):
    api_app.dependency_overrides[get_active_user_id] = lambda: USER_ID
    monkeypatch.setattr(AISettingsService, "reserve_usage", AsyncMock(return_value=False))


def _item(**overrides):
    return {
        "id": ITEM_ID,
        "user_id": USER_ID,
        "name": "Tee",
        "category": "tops",
        "condition": "clean",
        "is_favorite": False,
        "is_deleted": False,
        **{column: ["kept"] for column in ITEM_LISTS},
        **overrides,
    }


def _outfit(**overrides):
    return {
        "id": OUTFIT_ID,
        "user_id": USER_ID,
        "name": "Monday",
        "item_ids": [ITEM_ID],
        "style": "casual",
        "tags": ["kept"],
        "is_favorite": True,
        "is_draft": False,
        "is_public": True,
        "worn_count": 0,
        "created_at": NOW,
        "updated_at": NOW,
        **overrides,
    }


def test_a_mobile_item_edit_keeps_the_tags_and_clears_the_lists_it_shows(client, db):
    db.rows["items"] = [_item()]

    response = client.put(
        f"/api/v1/items/{ITEM_ID}",
        json={"name": "Tee 2", "brand": None, "colors": None, "occasion_tags": None, "tags": None},
    )

    assert response.status_code == 200
    item = response.json()["data"]
    assert (item["name"], item["tags"], item["colors"], item["occasion_tags"]) == ("Tee 2", ["kept"], [], [])
    assert db.rows["items"][0]["tags"] == ["kept"]
    assert db.rows["items"][0]["colors"] == []


@pytest.mark.parametrize("path", ["", "/categories"])
@pytest.mark.parametrize("column", LISTS)
def test_a_null_item_list_is_stored_as_an_empty_list(column, path, client, db):
    db.rows["items"] = [_item()]

    response = client.put(f"/api/v1/items/{ITEM_ID}{path}", json={column: None})

    assert response.status_code == 200
    assert response.json()["data"][column] == []
    assert db.rows["items"][0][column] == []


@pytest.mark.parametrize("column", ITEM_LISTS)
def test_an_empty_list_clears_the_column(column, client, db):
    db.rows["items"] = [_item()]

    response = client.put(f"/api/v1/items/{ITEM_ID}", json={column: []})

    assert response.json()["data"][column] == []
    assert db.rows["items"][0][column] == []


@pytest.mark.parametrize("nulls", [(f,) for f in ItemUpdate.model_fields] + [tuple(ItemUpdate.model_fields)])
def test_no_null_in_an_item_update_makes_a_response_the_model_forbids(nulls, client, db):
    db.rows["items"] = [_item()]

    response = client.put(f"/api/v1/items/{ITEM_ID}", json=dict.fromkeys(nulls))

    assert response.status_code == 200
    ItemBase.model_validate(response.json()["data"])
    ItemBase.model_validate(client.get(f"/api/v1/items/{ITEM_ID}").json()["data"])
    never_null = (*ITEM_LISTS, "name", "category", "condition", "is_favorite")
    assert [column for column in never_null if db.rows["items"][0][column] is None] == []


@pytest.mark.parametrize(
    "path",
    [f"/api/v1/items/{ITEM_ID}", "/api/v1/items", "/api/v1/items/search?q=Tee", "/api/v1/items/by-category/tops"],
)
def test_an_item_row_with_null_lists_reads_as_empty_lists(path, client, db):
    db.rows["items"] = [_item(**dict.fromkeys(ITEM_LISTS))]

    data = client.get(path).json()["data"]
    item = data["items"][0] if "items" in data else data

    assert {column: item[column] for column in ITEM_LISTS} == {column: [] for column in ITEM_LISTS}


def test_an_item_row_without_a_wear_count_reads_as_never_worn(client, db):
    db.rows["items"] = [_item(usage_times_worn=None)]

    assert client.get(f"/api/v1/items/{ITEM_ID}").json()["data"]["usage_times_worn"] == 0


def test_items_inside_an_outfit_read_null_lists_as_empty(client, db):
    db.rows["items"] = [_item(**dict.fromkeys(ITEM_LISTS))]
    db.rows["outfits"] = [_outfit()]

    listed = client.get("/api/v1/outfits").json()["data"]["outfits"][0]["items"]
    single = client.get(f"/api/v1/outfits/{OUTFIT_ID}").json()["data"]["items"]

    for item in (*listed, *single):
        assert {column: item[column] for column in ITEM_LISTS} == {column: [] for column in ITEM_LISTS}
    assert len(listed) == len(single) == 1


def test_a_mobile_outfit_edit_saves_and_clears_the_tags(client, db):
    """The app never sets ``item_ids`` here, so it sends null for a NOT NULL column."""
    db.rows["outfits"] = [_outfit()]

    response = client.put(
        f"/api/v1/outfits/{OUTFIT_ID}",
        json={
            "name": "Tuesday", "description": None, "item_ids": None, "style": None, "season": None,
            "occasion": None, "tags": None, "is_favorite": False, "is_draft": True, "is_public": False,
        },
    )

    assert response.status_code == 200
    row = db.rows["outfits"][0]
    assert (row["name"], row["item_ids"], row["style"], row["tags"]) == ("Tuesday", [ITEM_ID], None, [])
    assert (row["is_favorite"], row["is_draft"], row["is_public"]) == (False, True, False)
    assert client.get("/api/v1/outfits").status_code == 200


@pytest.mark.parametrize("field", list(OutfitUpdate.model_fields))
def test_no_null_in_an_outfit_update_breaks_the_reads(field, client, db):
    db.rows["outfits"] = [_outfit()]
    before = db.rows["outfits"][0][field] if field in db.rows["outfits"][0] else None

    assert client.put(f"/api/v1/outfits/{OUTFIT_ID}", json={field: None}).status_code == 200

    stored = db.rows["outfits"][0][field]
    if field in ("name", "item_ids", *OUTFIT_FLAGS):
        assert stored == before
    else:
        assert stored == ([] if field == "tags" else None)
    assert client.get("/api/v1/outfits").status_code == 200
    assert client.get(f"/api/v1/outfits/{OUTFIT_ID}").status_code == 200


def test_one_outfit_row_with_nulls_does_not_break_the_whole_list(client, db):
    broken = _outfit(**dict.fromkeys(("tags", "worn_count", *OUTFIT_FLAGS)))
    db.rows["outfits"] = [broken, _outfit(id=uuid5("other"))]

    response = client.get("/api/v1/outfits")

    assert response.status_code == 200
    first = next(o for o in response.json()["data"]["outfits"] if o["id"] == OUTFIT_ID)
    assert (first["tags"], first["worn_count"], first["is_draft"]) == ([], 0, True)


def test_a_shared_outfit_and_a_recommendation_read_null_lists_as_empty(client, db):
    db.rows["items"] = [_item(**dict.fromkeys(ITEM_LISTS))]
    db.rows["outfits"] = [_outfit()]
    db.rows["shared_outfits"] = [{"id": "s", "outfit_id": OUTFIT_ID, "visibility": "public", "created_at": NOW}]

    shared = client.get(f"/api/v1/outfits/public/{OUTFIT_ID}").json()["data"]["items"]
    recommended = _prepare_item_for_response(db.rows["items"][0])

    assert [item["colors"] for item in shared] == [[]]
    assert {column: recommended[column] for column in ITEM_LISTS} == {column: [] for column in ITEM_LISTS}
