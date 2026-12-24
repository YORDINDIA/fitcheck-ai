"""Which files a delete may take: only those of the rows being deleted."""

import pytest

from app.services.storage_service import StorageService
from tests.utils.fake_db import FakeDB

USER = "11111111-1111-1111-1111-111111111111"


def key(category, char):
    return f"users/{USER}/{category}/{char * 32}.png"


def wardrobe():
    """Two items with an original each, and two outfits."""
    return FakeDB(
        {
            "items": [
                {"id": "i1", "user_id": USER, "source_image_storage_path": key("sources", "a")},
                {"id": "i2", "user_id": USER, "source_image_storage_path": key("sources", "b")},
            ],
            "item_images": [
                {"item_id": "i1", "storage_path": key("items", "1")},
                {"item_id": "i2", "storage_path": key("items", "2")},
            ],
            "outfits": [{"id": "o1", "user_id": USER}, {"id": "o2", "user_id": USER}],
            "outfit_images": [
                {"outfit_id": "o1", "storage_path": key("outfits", "3")},
                {"outfit_id": "o2", "storage_path": key("outfits", "4")},
            ],
        }
    )


async def files(db, **scope):
    owned = await StorageService.resolve_owned_storage_paths(db, USER, **scope)
    return {path for path in owned["storage_paths"] if "_thumb" not in path}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scope, expected",
    [
        ({"item_ids": ["i1"]}, {key("sources", "a"), key("items", "1")}),
        ({"outfit_ids": ["o1"]}, {key("outfits", "3")}),
        ({"item_ids": []}, set()),
        ({"outfit_ids": []}, set()),
        (
            {"item_ids": ["i1"], "outfit_ids": ["o1"]},
            {key("sources", "a"), key("items", "1"), key("outfits", "3")},
        ),
        (
            {},
            {key("sources", "a"), key("sources", "b"), key("items", "1"), key("items", "2"),
             key("outfits", "3"), key("outfits", "4")},
        ),
    ],
)
async def test_a_delete_takes_only_the_files_of_its_own_rows(scope, expected):
    """Naming one kind used to select everything of the other kind: deleting an
    outfit deleted the images and originals of the whole wardrobe."""
    assert await files(wardrobe(), **scope) == expected
