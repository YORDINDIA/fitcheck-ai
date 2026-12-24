"""Which files a delete may take: only those of the rows being deleted."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from app.api.v1 import items as items_module
from app.services.social_import_job_store import SocialImportJobStore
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


SHARED = key("sources", "a")


@pytest.fixture
def siblings(monkeypatch):
    """Two items cut from the same photo, and a third with its own."""
    db = wardrobe()
    db.rows["items"][1]["source_image_storage_path"] = SHARED
    db.rows["items"].append(
        {"id": "i3", "user_id": USER, "source_image_storage_path": key("sources", "c")}
    )
    db.deleted = []

    async def delete(*, db, storage_paths, bucket=None):
        db.deleted.extend(path for path in storage_paths if "_thumb" not in path)
        return len(storage_paths)

    monkeypatch.setattr(StorageService, "delete_multiple_images", staticmethod(delete))
    monkeypatch.setattr(
        items_module,
        "get_vector_service",
        lambda: Mock(delete_item=AsyncMock(), batch_delete=AsyncMock()),
    )
    return db


async def delete_item(db, item_id):
    await items_module.delete_item(item_id=item_id, user_id=USER, db=db)


async def delete_batch(db, *item_ids):
    await items_module.batch_delete_items(
        request=items_module.BatchDeleteItemsRequest(item_ids=list(item_ids)),
        user_id=USER,
        db=db,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("delete", [delete_item, delete_batch])
async def test_a_shared_source_goes_with_the_last_item_that_uses_it(siblings, delete):
    await delete(siblings, "i1")
    assert siblings.deleted == [key("items", "1")]
    await delete(siblings, "i2")
    assert siblings.deleted.count(SHARED) == 1
    assert key("sources", "c") not in siblings.deleted


@pytest.mark.asyncio
async def test_a_batch_with_every_user_of_a_source_takes_it(siblings):
    await delete_batch(siblings, "i1", "i2")
    assert siblings.deleted.count(SHARED) == 1


@pytest.mark.asyncio
async def test_deletes_at_the_same_time_never_lose_a_used_source(siblings):
    await asyncio.gather(delete_item(siblings, "i1"), delete_item(siblings, "i3"))
    assert SHARED not in siblings.deleted
    assert key("sources", "c") in siblings.deleted


@pytest.mark.asyncio
async def test_an_item_that_stores_the_source_as_a_url_counts(siblings):
    siblings.rows["items"][1]["source_image_storage_path"] = (
        f"https://old.example/storage/v1/object/public/bucket/{SHARED}"
    )
    await delete_item(siblings, "i1")
    assert SHARED not in siblings.deleted


@pytest.mark.asyncio
async def test_a_source_is_kept_when_its_users_cannot_be_read(siblings, monkeypatch):
    async def unknown(*args, **kwargs):
        raise ConnectionError("db down")

    monkeypatch.setattr(StorageService, "sources_no_item_uses", staticmethod(unknown))
    await delete_item(siblings, "i3")
    assert siblings.deleted == []  # i3 has no image of its own


@pytest.mark.asyncio
async def test_account_deletion_takes_shared_sources_too(siblings):
    assert {SHARED, key("sources", "c")} <= await files(siblings)


_LIVE = ("processing", "paused_rate_limited", "awaiting_auth", "discovering", "created")
_UNFINISHED = ("queued", "processing", "awaiting_review", "buffered_ready")


@pytest.mark.asyncio
@pytest.mark.parametrize("job", [*_LIVE, "failed", "completed", "cancelled"])
async def test_a_source_an_import_still_needs_is_kept(siblings, job):
    """Exhaustive: job status x photo status. Approving saves items that point at
    the file. A failed import can still be reviewed, but processes nothing more."""
    source = key("sources", "c")
    for photo in (*_UNFINISHED, "approved", "rejected", "failed"):
        siblings.rows["social_import_jobs"] = [{"id": "j", "user_id": USER, "status": job}]
        siblings.rows["social_import_photos"] = [
            {
                "id": "p", "job_id": "j", "user_id": USER, "status": photo,
                "metadata": {"source_image_storage_path": source},
            }
        ]
        needed = (job in _LIVE and photo in _UNFINISHED) or (
            job == "failed" and photo in ("awaiting_review", "buffered_ready")
        )
        assert (source not in await files(siblings, item_ids=["i3"])) is needed, photo


def _import(user, char, path=None):
    """A live import of ``user`` with one photo up for review."""
    source = {"source_image_storage_path": path or key("sources", char)}
    row = {"user_id": user, "status": "processing"}
    photo = {"id": f"p{char}", "job_id": f"j{char}", "user_id": user, "metadata": source}
    return {"id": f"j{char}", **row}, {**photo, "status": "awaiting_review"}


@pytest.mark.asyncio
async def test_only_the_users_own_imports_are_read(siblings):
    jobs, photos = zip(_import(USER, "c"), _import("someone-else", "d"))
    siblings.rows.update(social_import_jobs=list(jobs), social_import_photos=list(photos))
    needed = await SocialImportJobStore.list_needed_sources(siblings, user_id=USER)
    assert needed == [key("sources", "c")]
    own = {table for table, op, col, value in siblings.filters if (op, col, value) == ("eq", "user_id", USER)}
    assert own == {"social_import_jobs", "social_import_photos"}


@pytest.mark.asyncio
async def test_a_source_an_import_stores_as_a_url_is_kept(siblings):
    url = f"https://old.example/storage/v1/object/public/bucket/{key('sources', 'c')}"
    [job, photo] = _import(USER, "c", path=url)
    siblings.rows.update(social_import_jobs=[job], social_import_photos=[photo])
    assert key("sources", "c") not in await files(siblings, item_ids=["i3"])


@pytest.mark.asyncio
async def test_imports_are_not_read_for_an_item_without_a_source(siblings):
    siblings.rows["items"][0]["source_image_storage_path"] = None
    await files(siblings, item_ids=["i1"])
    assert not [table for table, _ in siblings.selects if table.startswith("social_import")]


@pytest.mark.asyncio
async def test_a_source_is_kept_when_the_imports_cannot_be_read(siblings, monkeypatch):
    table = siblings.table

    def broken(name):
        if name.startswith("social_import"):
            raise ConnectionError("db down")
        return table(name)

    monkeypatch.setattr(siblings, "table", broken)
    await delete_item(siblings, "i3")
    assert siblings.deleted == []
    assert [item["id"] for item in siblings.rows["items"]] == ["i1", "i2"]


@pytest.mark.asyncio
async def test_an_approval_during_the_delete_keeps_its_source(siblings, monkeypatch):
    """The approval inserts its item and then marks the photo approved. When all
    of that happens between the two usage reads, one of them must still see it."""
    source = key("sources", "c")
    siblings.rows["social_import_jobs"] = [{"id": "j", "user_id": USER, "status": "processing"}]
    siblings.rows["social_import_photos"] = [
        {
            "id": "p", "job_id": "j", "user_id": USER, "status": "awaiting_review",
            "metadata": {"source_image_storage_path": source},
        }
    ]

    def then_approve(read):
        async def wrapper(*args, **kwargs):
            result = await read(*args, **kwargs)
            siblings.rows["social_import_photos"][0]["status"] = "approved"
            siblings.rows["items"].append(
                {"id": "i4", "user_id": USER, "source_image_storage_path": source}
            )
            return result

        return staticmethod(wrapper)

    for owner, name in (
        (SocialImportJobStore, "list_needed_sources"),
        (StorageService, "sources_no_item_uses"),
    ):
        monkeypatch.setattr(owner, name, then_approve(getattr(owner, name)))
    assert source not in await files(siblings, item_ids=["i3"])
