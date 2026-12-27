"""No failure, cancel or second server may cost a wardrobe item its photo.

Drives the real pipeline and job store over an in-memory database; only the
providers, storage and quota are fakes.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections import Counter
from datetime import timedelta
from weakref import WeakValueDictionary

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.exceptions import ServiceError, SocialImportPhotoStateError, StorageServiceError
from app.services import social_import_pipeline_service as pipeline_mod
from app.services import storage_service as storage_module
from app.services.social_import_job_store import SocialImportJobStore, is_being_saved
from app.services.social_import_pipeline_service import SocialImportPipelineService
from app.services.storage_service import StorageService
from app.utils.datetime_util import utcnow

from tests.utils.fake_db import FakeDB
from tests.utils.social_import_helpers import SocialWorld

pytestmark = pytest.mark.asyncio


class OtherServer(SocialImportPipelineService):
    """The same code in another process: it shares the database, not the locks."""

    _locks = WeakValueDictionary()
    _tasks = {}


def _review(monkeypatch, items=1):
    """One photo up for review, with its stored original."""
    world = SocialWorld(monkeypatch, photos=1, statuses={1: "awaiting_review"})
    world.add_items(1, count=items)
    world.source = world.add_source(1)
    return world


def _wardrobe(world):
    return world.db._rows_for("items")


def _break(world, table, mode, times=1, after=False):
    """Make the next ``times`` writes of ``mode`` to ``table`` raise; with
    ``after``, only once they are stored (the answer was lost)."""
    left = [times]
    real_table = world.db.table

    def table_(name):
        builder = real_table(name)
        if name == table:
            execute = builder.execute

            def failing():
                if builder._mode != mode or not left[0]:
                    return execute()
                left[0] -= 1
                if after:
                    execute()
                raise ConnectionError("db down")

            builder.execute = failing
        return builder

    world.db.table = table_


def _check(world):
    """Every wardrobe item still has its original, and none exists twice."""
    for item in _wardrobe(world):
        assert item["source_image_storage_path"] in world.sources
    names = Counter(item["name"] for item in _wardrobe(world))
    assert all(count == 1 for count in names.values()), names


async def _broken_approval(world):
    _break(world, "social_import_items", "update")
    with pytest.raises(ServiceError):
        await world.service().approve_photo("job-1", "photo-1")
    assert len(_wardrobe(world)) == 1
    assert world.photo(1)["status"] == "awaiting_review"


@pytest.mark.parametrize("ending", ["cancel_job", "reject_photo"])
async def test_an_item_whose_saved_mark_failed_keeps_its_source(monkeypatch, ending):
    world = _review(monkeypatch)
    await _broken_approval(world)
    args = ("job-1",) if ending == "cancel_job" else ("job-1", "photo-1")
    await getattr(world.service(), ending)(*args)
    await world.drained()
    assert len(_wardrobe(world)) == 1
    assert world.sources == {world.source}


async def test_approving_again_after_a_failed_mark_does_not_save_twice(monkeypatch):
    world = _review(monkeypatch)
    await _broken_approval(world)
    _wardrobe(world)[0]["name"] = "Renamed by the user"
    result = await world.service().approve_photo("job-1", "photo-1")
    await world.drained()
    assert result["saved_count"] == 1
    assert [item["name"] for item in _wardrobe(world)] == ["Renamed by the user"]
    assert len(world.db._rows_for("item_images")) == 1
    assert world.rows("items")[0]["status"] == "saved"
    assert world.rows("items")[0]["saved_item_id"] == _wardrobe(world)[0]["id"]
    assert world.sources == {world.source} and world.temp == set()
    assert len(world.saved) == 1  # not copied again


def _break_copy(monkeypatch, times=1):
    left = [times]
    real_copy = StorageService.copy_temp_image_to_item

    async def failing(**kwargs):
        if left[0]:
            left[0] -= 1
            raise StorageServiceError("503 slow down")
        return await real_copy(**kwargs)

    monkeypatch.setattr(StorageService, "copy_temp_image_to_item", staticmethod(failing))


_SAVE_STEPS = [
    "copy",
    ("items", "insert"),
    ("item_images", "insert"),
    ("social_import_items", "update"),
]


def _break_step(world, monkeypatch, step, times=1):
    if step == "copy":
        _break_copy(monkeypatch, times)
    else:
        _break(world, *step, times=times)


@pytest.mark.parametrize("status", ["generated", "edited"])
@pytest.mark.parametrize("step", _SAVE_STEPS)
async def test_an_item_that_could_not_be_saved_can_be_saved_later(monkeypatch, step, status):
    world = _review(monkeypatch, items=3)
    for item in world.rows("items"):
        item.update(status=status, name=item["id"])
    _break_step(world, monkeypatch, step)

    with pytest.raises(ServiceError, match="1 of 3 items could not be saved") as error:
        await world.service().approve_photo("job-1", "photo-1")
    assert error.value.status_code == 503  # the web app retries it by itself

    assert [i["status"] for i in world.rows("items")] == [status, "saved", "saved"]
    assert world.rows("items")[0]["generation_error"].startswith("Save failed: ")
    assert world.photo(1)["status"] == "awaiting_review"
    assert not is_being_saved(world.photo(1))
    assert world.job["status"] == "processing"
    assert world.temp == {"temp/seed-1-0"} and world.sources == {world.source}

    result = await world.service().approve_photo("job-1", "photo-1")
    await world.drained()

    # The answer names every item of the photo: the first one was an error.
    ids = {i["id"] for i in world.rows("items")}
    assert result["saved_count"] == 3 and {i["id"] for i in result["saved_items"]} == ids
    assert {i["id"] for i in _wardrobe(world)} == ids and len(_wardrobe(world)) == 3
    assert len(world.db._rows_for("item_images")) == 3
    assert {i["generation_error"] for i in world.rows("items")} == {None}
    assert world.job["status"] == "completed"
    assert world.temp == set() and world.sources == {world.source}


@pytest.mark.parametrize("step", _SAVE_STEPS)
async def test_when_no_item_can_be_saved_nothing_is_lost(monkeypatch, step):
    world = _review(monkeypatch, items=2)
    world.photo(1)["metadata"]["saving_since"] = "2026-01-01T00:00:00+00:00"  # dead
    # Each item fails, and so does the note about it.
    _break_step(world, monkeypatch, step, times=4 if step == _SAVE_STEPS[-1] else 2)
    with pytest.raises(ServiceError, match="2 of 2 items"):
        await world.service().approve_photo("job-1", "photo-1")
    assert world.photo(1)["status"] == "awaiting_review"
    assert "saving_since" not in world.photo(1)["metadata"]
    assert len(world.temp) == 2 and world.sources == {world.source}
    assert (await world.service().approve_photo("job-1", "photo-1"))["saved_count"] == 2
    assert len(_wardrobe(world)) == 2


async def test_a_photo_with_an_item_that_never_saves_can_be_rejected(monkeypatch):
    world = _review(monkeypatch, items=2)
    world.temp.discard("temp/seed-1-0")
    for _ in range(2):
        with pytest.raises(ServiceError):
            await world.service().approve_photo("job-1", "photo-1")
    await world.service().reject_photo("job-1", "photo-1")
    await world.drained()
    assert [i["status"] for i in world.rows("items")] == ["discarded", "saved"]
    assert [i["id"] for i in _wardrobe(world)] == ["item-1-1"]
    assert world.sources == {world.source} and world.temp == set()
    assert world.job["status"] == "completed"


async def test_an_item_deleted_between_two_approvals_does_not_come_back(monkeypatch):
    world = _review(monkeypatch, items=2)
    _break_copy(monkeypatch)
    with pytest.raises(ServiceError):
        await world.service().approve_photo("job-1", "photo-1")
    _wardrobe(world).clear()
    world.rows("items")[1]["saved_item_id"] = None  # ON DELETE SET NULL
    result = await world.service().approve_photo("job-1", "photo-1")
    assert [i["id"] for i in result["saved_items"]] == ["item-1-0"]
    assert [i["id"] for i in _wardrobe(world)] == ["item-1-0"]


async def test_a_second_approval_at_once_is_refused(monkeypatch):
    """On another server. It leaves the mark alone, so a reject cannot delete the
    files being saved; when the first one fails too, no mark stays behind."""
    world = _review(monkeypatch)
    approval, go = await _parked_approval(world, monkeypatch)
    other = OtherServer(user_id="user-1", db=world.db)
    with monkeypatch.context() as patch:
        _break_copy(patch)
        for review in (other.approve_photo, other.reject_photo):
            with pytest.raises(SocialImportPhotoStateError, match="already being saved. .* in a few minutes"):
                await review("job-1", "photo-1")
    _break(world, "item_images", "insert")
    go.set()
    with pytest.raises(ServiceError):
        await approval
    assert not is_being_saved(world.photo(1))
    assert await other.reject_photo("job-1", "photo-1") == {"rejected": True}
    await asyncio.gather(*OtherServer._tasks.values())


@pytest.mark.parametrize("first_fails", [True, False])
async def test_an_approval_that_took_too_long_leaves_the_next_ones_mark(monkeypatch, first_fails):
    """After 10 minutes another server may save the photo as well."""
    world = _review(monkeypatch)
    expired = (utcnow() - timedelta(seconds=610)).isoformat()
    with monkeypatch.context() as patch:
        patch.setattr(pipeline_mod, "utcnow_iso", lambda: expired)
        first, go_first = await _parked_approval(world, patch)
    other = OtherServer(user_id="user-1", db=world.db)
    second, go_second = await _parked_approval(world, monkeypatch, other)
    if first_fails:
        _break(world, "social_import_items", "update", times=2)
    go_first.set()
    await asyncio.wait({first})
    assert world.photo(1)["status"] == "awaiting_review"
    assert is_being_saved(world.photo(1))
    go_second.set()
    assert (await second)["saved_count"] == 1
    await world.drained()
    assert world.photo(1)["status"] == "approved"
    assert len(_wardrobe(world)) == 1 and world.sources == {world.source}


@pytest.mark.parametrize("table, after", [("item_images", False), ("items", True)])
async def test_a_half_written_item_is_not_left_in_the_wardrobe(monkeypatch, table, after):
    world = _review(monkeypatch)
    _break(world, table, "insert", after=after)
    with pytest.raises(ServiceError):
        await world.service().approve_photo("job-1", "photo-1")
    assert _wardrobe(world) == []


async def test_a_failed_image_row_that_cannot_be_undone_is_completed_later(monkeypatch):
    world = _review(monkeypatch)
    _break(world, "item_images", "insert")
    _break(world, "items", "delete")
    with pytest.raises(ServiceError):
        await world.service().approve_photo("job-1", "photo-1")
    assert len(_wardrobe(world)) == 1
    assert world.sources == {world.source}
    await world.service().approve_photo("job-1", "photo-1")
    assert len(_wardrobe(world)) == len(world.db._rows_for("item_images")) == 1


@pytest.mark.parametrize("table", ["item_images", "social_import_items"])
async def test_a_lost_answer_is_not_a_failed_save(monkeypatch, table):
    world = _review(monkeypatch)
    mode = "insert" if table == "item_images" else "update"
    _break(world, table, mode, after=True)
    result = await world.service().approve_photo("job-1", "photo-1")
    await world.drained()
    assert result["saved_count"] == 1
    assert len(_wardrobe(world)) == len(world.db._rows_for("item_images")) == 1
    assert world.rows("items")[0]["status"] == "saved"
    assert world.temp == set()


async def test_sources_stay_when_the_wardrobe_cannot_be_read(monkeypatch):
    world = _review(monkeypatch)

    async def unknown(*args, **kwargs):
        raise ConnectionError("db down")

    monkeypatch.setattr(StorageService, "sources_no_item_uses", staticmethod(unknown))
    assert await world.service().cancel_job("job-1") is True
    assert world.sources == {world.source}
    assert world.temp == set()


async def _parked_approval(world, monkeypatch, server=None):
    """An approval that waits between reading the image and storing the item."""
    copying, go = asyncio.Event(), asyncio.Event()
    real_copy = StorageService.copy_temp_image_to_item

    async def slow_copy(**kwargs):
        promoted = await real_copy(**kwargs)
        copying.set()
        await go.wait()
        return promoted

    monkeypatch.setattr(StorageService, "copy_temp_image_to_item", staticmethod(slow_copy))
    approval = asyncio.create_task(
        (server or world.service()).approve_photo("job-1", "photo-1")
    )
    await asyncio.wait_for(copying.wait(), 2)
    return approval, go


async def test_a_cancel_on_another_server_waits_for_the_approval(monkeypatch):
    world = _review(monkeypatch, items=3)
    approval, go = await _parked_approval(world, monkeypatch)
    await OtherServer(user_id="user-1", db=world.db).cancel_job("job-1")
    assert world.sources == {world.source}
    _break(world, "item_images", "insert")  # an image nobody else will delete now
    go.set()
    with pytest.raises(ServiceError):
        await approval
    assert len(_wardrobe(world)) == 2
    await world.drained()
    assert world.job["status"] == "cancelled"
    assert world.sources == {world.source} and world.temp == set()


async def test_a_reject_on_another_server_is_refused_during_an_approval(monkeypatch):
    world = _review(monkeypatch)
    approval, go = await _parked_approval(world, monkeypatch)
    with pytest.raises(SocialImportPhotoStateError):
        await OtherServer(user_id="user-1", db=world.db).reject_photo("job-1", "photo-1")
    # Not rejected in between either: the approval may still fail and be repeated.
    assert world.photo(1)["status"] == "awaiting_review"
    go.set()
    await approval
    await world.drained()
    assert world.photo(1)["status"] == "approved"
    assert world.rows("items")[0]["status"] == "saved"
    assert world.sources == {world.source}


@pytest.mark.parametrize("other", ["cancel_job", "reject_photo"])
async def test_an_approval_that_starts_too_late_saves_nothing(monkeypatch, other):
    """The other server acts after the approval checked the photo and before it
    marked it."""
    world = _review(monkeypatch)
    service = world.service()
    begin = service._begin_saving

    async def late(job_id, photo, marked):
        args = (job_id,) if other == "cancel_job" else (job_id, photo["id"])
        await getattr(OtherServer(user_id="user-1", db=world.db), other)(*args)
        await begin(job_id, photo, marked)

    monkeypatch.setattr(service, "_begin_saving", late)
    with pytest.raises(SocialImportPhotoStateError):
        await service.approve_photo("job-1", "photo-1")
    await asyncio.gather(*OtherServer._tasks.values())
    assert _wardrobe(world) == []
    assert world.sources == set() and world.temp == set()
    assert not is_being_saved(world.photo(1))


async def test_a_reject_that_loses_the_race_deletes_nothing(monkeypatch):
    """The approval marks the photo between the reject's read and its write."""
    world = _review(monkeypatch)
    other = OtherServer(user_id="user-1", db=world.db)
    require = other._require_reviewable

    async def then_marked(job_id, photo_id, action):
        photo = await require(job_id, photo_id, action)
        world.photo(1)["metadata"]["saving_since"] = utcnow().isoformat()
        return photo

    monkeypatch.setattr(other, "_require_reviewable", then_marked)
    with pytest.raises(SocialImportPhotoStateError):
        await other.reject_photo("job-1", "photo-1")
    assert world.sources == {world.source} and len(world.temp) == 1
    assert world.rows("items")[0]["status"] == "generated"
    assert world.photo(1)["status"] == "awaiting_review"


async def test_a_reject_after_the_approval_changes_nothing(monkeypatch):
    """The whole approval happens between the reject's read and its write."""
    world = _review(monkeypatch)
    other = OtherServer(user_id="user-1", db=world.db)
    require = other._require_reviewable

    async def then_approved(job_id, photo_id, action):
        photo = await require(job_id, photo_id, action)
        await world.service().approve_photo(job_id, photo_id)
        return photo

    monkeypatch.setattr(other, "_require_reviewable", then_approved)
    with pytest.raises(SocialImportPhotoStateError):
        await other.reject_photo("job-1", "photo-1")
    await world.drained()
    assert world.photo(1)["status"] == "approved"


async def test_a_slower_approval_does_not_unmark_a_saved_item(monkeypatch):
    """Another server saves the item and deletes its image before the copy here,
    which took more than 10 minutes."""
    world = _review(monkeypatch)
    real_copy = StorageService.copy_temp_image_to_item
    copies = []

    async def copy_after_the_other(**kwargs):
        copies.append(1)
        if len(copies) == 1:
            world.photo(1)["metadata"]["saving_since"] = "2026-01-01T00:00:00+00:00"
            other = OtherServer(user_id="user-1", db=world.db)
            assert (await other.approve_photo("job-1", "photo-1"))["saved_count"] == 1
        return await real_copy(**kwargs)

    monkeypatch.setattr(
        StorageService, "copy_temp_image_to_item", staticmethod(copy_after_the_other)
    )
    await world.service().approve_photo("job-1", "photo-1")
    await world.drained()
    await asyncio.gather(*OtherServer._tasks.values())
    assert world.rows("items")[0]["status"] == "saved"
    assert len(_wardrobe(world)) == 1


@pytest.mark.parametrize("age, kept", [(0, True), (590, True), (610, False)])
async def test_a_dead_approval_blocks_the_cleanup_for_a_while_only(monkeypatch, age, kept):
    world = _review(monkeypatch)
    since = (utcnow() - timedelta(seconds=age)).isoformat()
    world.photo(1)["metadata"]["saving_since"] = since
    await world.service().cancel_job("job-1")
    assert (world.sources == {world.source}) is kept
    assert (len(world.temp) == 1) is kept


@pytest.mark.parametrize("ending", ["cancel_job", "reject_photo"])
async def test_a_mark_whose_answer_was_lost_does_not_stay(monkeypatch, ending):
    """No approval is running, so nothing may wait for one."""
    world = _review(monkeypatch)
    _break(world, "social_import_photos", "update", after=True)
    with pytest.raises(ConnectionError):
        await world.service().approve_photo("job-1", "photo-1")
    assert not is_being_saved(world.photo(1))
    args = ("job-1",) if ending == "cancel_job" else ("job-1", "photo-1")
    await getattr(world.service(), ending)(*args)
    await world.drained()
    assert world.sources == world.temp == set()


async def test_a_failed_unmark_is_repeated(monkeypatch):
    """One short outage: the copy fails and so do the first writes after it. The
    answer says to approve again, so that must work."""
    world = _review(monkeypatch)

    async def outage(**kwargs):
        _break(world, "social_import_photos", "update", times=2)
        raise StorageServiceError("503 slow down")

    with monkeypatch.context() as patch:
        patch.setattr(StorageService, "copy_temp_image_to_item", staticmethod(outage))
        with pytest.raises(ServiceError, match="approve the photo again"):
            await world.service().approve_photo("job-1", "photo-1")
    assert (await world.service().approve_photo("job-1", "photo-1"))["saved_count"] == 1


async def test_a_mark_that_lands_after_a_cancel_does_not_stay(monkeypatch):
    """Cancelling the request does not stop the write in its worker thread."""
    world = _review(monkeypatch)
    writing, real_table = threading.Event(), world.db.table

    def slow_first_update(name):
        builder = real_table(name)
        execute = builder.execute

        def slow():
            if builder._mode == "update" and not writing.is_set():
                writing.set()
                time.sleep(0.1)
            return execute()

        builder.execute = slow
        return builder

    world.db.table = slow_first_update
    approval = asyncio.create_task(world.service().approve_photo("job-1", "photo-1"))
    await world.until(writing.is_set)
    approval.cancel()
    await asyncio.wait({approval})
    await asyncio.sleep(0.2)
    assert approval.cancelled()
    assert "saving_since" not in world.photo(1)["metadata"]


@pytest.mark.parametrize("cancels", [1, 2])
async def test_images_a_dead_approval_blocked_go_when_its_mark_expires(monkeypatch, cancels):
    world = _review(monkeypatch)
    world.photo(1)["metadata"]["saving_since"] = utcnow().isoformat()
    waits, expired = [], asyncio.Event()
    real_sleep = asyncio.sleep

    async def sleep(seconds, *args):
        if seconds < 60:
            return await real_sleep(seconds, *args)
        waits.append(seconds)
        await expired.wait()

    monkeypatch.setattr(asyncio, "sleep", sleep)
    for _ in range(cancels):
        await world.service().cancel_job("job-1")
    await world.until(lambda: len(waits) == cancels)
    assert world.sources == {world.source} and len(world.temp) == 1
    assert all(seconds > 600 for seconds in waits)

    world.photo(1)["metadata"]["saving_since"] = (utcnow() - timedelta(seconds=601)).isoformat()
    expired.set()
    await world.until(lambda: not world.sources and not world.temp)


async def test_two_servers_approving_at_once_save_each_item_once(monkeypatch):
    world = _review(monkeypatch, items=3)
    other = OtherServer(user_id="user-1", db=world.db)
    await asyncio.gather(
        world.service().approve_photo("job-1", "photo-1"),
        other.approve_photo("job-1", "photo-1"),
        return_exceptions=True,
    )
    await world.drained()
    await asyncio.gather(*OtherServer._tasks.values())
    assert len(_wardrobe(world)) == len(world.db._rows_for("item_images")) == 3
    assert {item["status"] for item in world.rows("items")} == {"saved"}
    assert world.sources == {world.source}


_WRITES = [
    ("items", "insert"),
    ("item_images", "insert"),
    ("items", "delete"),
    ("social_import_items", "update"),
    ("social_import_photos", "update"),
    ("social_import_jobs", "update"),
    ("social_import_events", "insert"),
]


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    broken=st.lists(st.tuples(st.sampled_from(_WRITES), st.booleans()), max_size=3),
    steps=st.lists(
        st.tuples(
            st.sampled_from(["approve_photo", "reject_photo", "cancel_job"]), st.booleans()
        ),
        min_size=1,
        max_size=4,
    ),
    together=st.booleans(),
)
async def test_no_wardrobe_item_ever_loses_its_source(monkeypatch, broken, steps, together):
    """Any failed or unanswered writes, any reviews and cancels, in turn or at
    once, on one server or two."""
    with monkeypatch.context() as patch:
        world = _review(patch, items=2)
        for n, item in enumerate(world.rows("items")):
            item["name"] = f"item {n}"
        for (table, mode), after in broken:
            _break(world, table, mode, after=after)
        servers = (world.service(), OtherServer(user_id="user-1", db=world.db))

        async def act(step):
            name, second = step
            args = ("job-1",) if name == "cancel_job" else ("job-1", "photo-1")
            try:
                await getattr(servers[second], name)(*args)
            except (ServiceError, SocialImportPhotoStateError, ConnectionError, RuntimeError):
                pass
            _check(world)

        if together:
            await asyncio.gather(*map(act, steps))
        else:
            for step in steps:
                await act(step)
        for server in servers:
            await asyncio.gather(*server._tasks.values(), return_exceptions=True)
        _check(world)
        saved = {i["id"] for i in world.rows("items") if i["status"] == "saved"}
        assert saved <= {item["id"] for item in _wardrobe(world)}

        # Whatever failed: a photo still up for review can be saved in full.
        if world.photo(1)["status"] == "awaiting_review" and world.job["status"] != "cancelled":
            world.db.table = type(world.db).table.__get__(world.db)
            assert (await world.service().approve_photo("job-1", "photo-1"))["saved_count"] == 2
            await world.drained()
            _check(world)
            assert len(_wardrobe(world)) == 2 and world.temp == set()


async def test_a_photo_being_saved_is_not_listed(monkeypatch):
    world = _review(monkeypatch)
    scope = {"job_id": "job-1", "user_id": "user-1"}
    listed = await SocialImportJobStore.list_unsaved_image_paths(world.db, **scope)
    assert listed == (["temp/seed-1-0"], [world.source])
    world.photo(1)["metadata"]["saving_since"] = utcnow().isoformat()
    assert await SocialImportJobStore.list_unsaved_image_paths(world.db, **scope) == ([], [])


@pytest.mark.parametrize("position", range(5))
async def test_the_user_of_a_source_is_found_on_any_page(monkeypatch, position):
    monkeypatch.setattr(storage_module, "_ITEMS_PAGE_SIZE", 2)
    rows = [
        {"id": f"i{n}", "user_id": "u", "source_image_storage_path": f"users/u/sources/{n}.png"}
        for n in range(5)
    ]
    rows[position]["source_image_storage_path"] = "users/u/sources/a.png"
    rows.append({"id": "i9", "user_id": "u", "source_image_storage_path": None})
    free = await StorageService.sources_no_item_uses(
        FakeDB({"items": rows}), "u", ["users/u/sources/a.png", "users/u/sources/b.png"]
    )
    assert free == ["users/u/sources/b.png"]
