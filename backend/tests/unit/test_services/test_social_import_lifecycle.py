"""What an import leaves behind: credentials, temp images, quota, counts and
the source photo on saved items.

Drives the real pipeline and job store over an in-memory database; only the
providers, storage and quota are fakes.
"""

from __future__ import annotations

import asyncio
import threading
from datetime import date

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.concurrency import EXTRACTION_SEMAPHORE
from app.core.exceptions import AIServiceError, SocialImportError, SocialImportPhotoStateError
from app.models.social_import import SocialImportItemStatus
from app.services import social_import_pipeline_service as pipeline_mod
from app.services.ai_settings_service import AISettingsService
from app.services.social_auth_service import SocialAuthService
from app.services.social_import_event_service import SocialImportEventService
from app.services.social_import_job_store import SocialImportJobStore
from app.services.social_import_pipeline_service import SocialImportPipelineService
from app.services.storage_service import StorageService

from tests.utils.social_import_helpers import SocialWorld

pytestmark = pytest.mark.asyncio


def _session(job_id="job-1", expires_at="2999-01-01T00:00:00+00:00"):
    return {"job_id": job_id, "user_id": "user-1", "expires_at": expires_at}


async def _run(world):
    service = world.service()
    await service.schedule_job(service, "job-1")
    await world.drained()
    return service


# ---------------------------------------------------------------------------
# Credentials and temp images
# ---------------------------------------------------------------------------


async def _complete(world, monkeypatch):
    world.rows("photos").clear()
    await _run(world)


async def _cancel(world, monkeypatch):
    await world.service().cancel_job("job-1")


async def _fail(world, monkeypatch):
    async def boom(self, job_id):
        raise RuntimeError("boom")

    monkeypatch.setattr(SocialImportPipelineService, "_run_queue", boom)
    await _run(world)


async def _run_out_of_capacity(world, monkeypatch):
    world.job["metadata"] = {"capacity_retry_attempts": 5}
    await world.service()._handle_capacity_exhaustion("job-1")


ENDINGS = {
    "completed": (_complete, "job_completed"),
    "cancelled": (_cancel, "job_cancelled"),
    "failed": (_fail, "job_failed"),
    "failed_capacity": (_run_out_of_capacity, "job_failed"),
}


@pytest.mark.parametrize("ending", ENDINGS)
async def test_every_ending_deletes_the_credentials(monkeypatch, ending):
    world = SocialWorld(monkeypatch)
    world.rows("auth_sessions").extend([_session(), _session("other-job")])
    end, event = ENDINGS[ending]

    await end(world, monkeypatch)

    assert world.job["status"] == ending.split("_")[0]
    assert [row["job_id"] for row in world.rows("auth_sessions")] == ["other-job"]
    assert world.events(event) == [event]


@pytest.mark.parametrize("ending", ENDINGS)
async def test_cleanup_errors_do_not_hide_the_ending(monkeypatch, ending):
    world = SocialWorld(monkeypatch)

    async def down(*args, **kwargs):
        raise ConnectionError("db down")

    monkeypatch.setattr(SocialImportJobStore, "delete_job_artifacts", staticmethod(down))
    monkeypatch.setattr(StorageService, "cleanup_temp_images", staticmethod(down))
    world.add_items(1)
    end, event = ENDINGS[ending]

    await end(world, monkeypatch)

    assert world.events(event) == [event]


async def test_a_run_deletes_expired_credentials_of_abandoned_imports(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1)
    world.rows("auth_sessions").extend(
        [_session("abandoned", "2000-01-01T00:00:00+00:00"), _session("waiting")]
    )
    await _run(world)
    assert [row["job_id"] for row in world.rows("auth_sessions")] == ["waiting"]


async def test_credentials_go_first_and_a_repeated_cancel_finishes_the_cleanup(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1)
    world.add_items(1)
    world.rows("auth_sessions").append(_session())
    seen = []

    async def dies(db, paths):
        seen.append(len(world.rows("auth_sessions")))
        raise asyncio.CancelledError

    real_cleanup = StorageService.cleanup_temp_images
    monkeypatch.setattr(StorageService, "cleanup_temp_images", staticmethod(dies))
    with pytest.raises(asyncio.CancelledError):
        await world.service().cancel_job("job-1")
    assert seen == [0]
    assert world.temp

    monkeypatch.setattr(StorageService, "cleanup_temp_images", staticmethod(real_cleanup))
    assert await world.service().cancel_job("job-1") is False
    assert world.temp == set()


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled"])
async def test_an_account_choice_is_not_stored_for_an_ended_import(monkeypatch, status):
    world = SocialWorld(monkeypatch, job={"status": status})
    with pytest.raises(SocialImportError):
        await world.service().store_account_choice(
            "job-1", provider_access_token="t", candidates=[]
        )
    assert world.rows("auth_sessions") == []


async def test_a_cancel_removes_an_account_choice_that_is_being_stored(monkeypatch):
    world = SocialWorld(monkeypatch)
    storing = asyncio.Event()

    async def slow_store(db, **session):
        storing.set()
        await asyncio.sleep(0.05)
        world.rows("auth_sessions").append(_session())

    monkeypatch.setattr(SocialAuthService, "store_selection_pending_session", staticmethod(slow_store))
    choice = asyncio.create_task(
        world.service().store_account_choice("job-1", provider_access_token="t", candidates=[])
    )
    await storing.wait()
    await world.service().cancel_job("job-1")
    await choice
    assert world.rows("auth_sessions") == []


async def test_credentials_of_an_abandoned_sign_in_are_deleted_after_they_expire(monkeypatch):
    world = SocialWorld(monkeypatch)
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    world.rows("auth_sessions").append(_session("job-1", "2000-01-01T00:00:00+00:00"))
    monkeypatch.setattr(pipeline_mod.asyncio, "sleep", sleep)
    await world.service()._purge_credentials_after_expiry("job-1")
    assert slept == [121 * 60]
    assert world.rows("auth_sessions") == []


async def test_sources_of_photos_nobody_kept_are_deleted(monkeypatch):
    world = SocialWorld(monkeypatch, photos=2)
    service = await _run(world)
    assert world.sources == {"sources/1.jpg", "sources/2.jpg"}
    await service.approve_photo("job-1", "photo-1")
    await service.reject_photo("job-1", "photo-2")
    assert world.sources == {"sources/1.jpg"}
    await world.drained()
    assert world.job["status"] == "completed"
    assert world.sources == {"sources/1.jpg"}


async def test_a_failed_import_keeps_what_can_still_be_reviewed(monkeypatch):
    world = SocialWorld(monkeypatch, photos=3)
    await _run(world)
    world.photo(2)["status"] = "failed"
    await world.service()._fail_job("job-1", "boom")
    assert world.sources == {"sources/1.jpg"}
    assert len(world.temp) == 1

    assert (await world.service().approve_photo("job-1", "photo-1"))["saved_count"] == 1
    await world.drained()
    assert world.sources == {"sources/1.jpg"}


async def test_a_retried_photo_does_not_upload_its_source_again(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1)
    uploads = []
    real_upload = StorageService.upload_source_image

    async def count(**kwargs):
        uploads.append(1)
        return await real_upload(**kwargs)

    async def busy(user_id, db):
        raise _capacity_error()

    monkeypatch.setattr(StorageService, "upload_source_image", staticmethod(count))
    with monkeypatch.context() as patch:
        patch.setattr(pipeline_mod, "get_image_generation_agent", busy)
        await _process(world)
    assert world.photo(1)["status"] == "queued"
    await _process(world)
    assert world.photo(1)["status"] == "awaiting_review"
    assert len(uploads) == 1


async def test_cleanup_finds_temp_images_past_the_row_cap(monkeypatch):
    world = SocialWorld(monkeypatch, photos=0)
    world.add_items(1, count=2100)
    world.rows("items")[5]["status"] = "saved"
    kept = world.rows("items")[5]["generated_storage_path"]

    await world.service().cancel_job("job-1")

    assert world.temp == {kept}


async def test_counts_are_right_past_the_row_cap(monkeypatch):
    world = SocialWorld(monkeypatch, photos=2100)
    for photo in world.rows("photos")[:300]:
        photo["status"] = "approved"
    counts = await SocialImportJobStore.count_by_status(
        world.db, job_id="job-1", user_id="user-1"
    )
    assert counts == {"queued": 1800, "approved": 300}


# ---------------------------------------------------------------------------
# Quota
# ---------------------------------------------------------------------------


def _capacity_error():
    error = AIServiceError("busy")
    error.error_kind = "upstream_quota"
    return error


async def _process(world):
    photo = await SocialImportJobStore.claim_next_queued_photo(
        world.db, job_id="job-1", user_id="user-1"
    )
    await world.service()._process_single_photo("job-1", photo)


async def test_items_never_sent_to_the_generator_are_refunded(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1, items_per_photo=3)

    async def no_agent(user_id, db):
        raise RuntimeError("no generator")

    monkeypatch.setattr(pipeline_mod, "get_image_generation_agent", no_agent)
    await _process(world)

    assert world.photo(1)["status"] == "failed"
    assert world.quota == {"extraction": 1, "generation": 0}


async def test_failed_generation_calls_stay_charged(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1, items_per_photo=3)
    world.generation_error = RuntimeError("bad prompt")
    await _process(world)
    assert world.quota == {"extraction": 1, "generation": 3}


async def test_cancel_refunds_what_was_not_attempted(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1, items_per_photo=3)
    started = asyncio.Event()

    class Parked:
        async def generate_product_image(self, **kwargs):
            started.set()
            await asyncio.Event().wait()

    async def agent(user_id, db):
        return Parked()

    monkeypatch.setattr(pipeline_mod, "get_image_generation_agent", agent)
    service = world.service()
    await service.schedule_job(service, "job-1")
    await asyncio.wait_for(started.wait(), 2)
    await service.cancel_job("job-1")
    assert world.quota == {"extraction": 1, "generation": 1}


@pytest.mark.parametrize("operation", ["extraction", "generation"])
async def test_cancel_while_quota_is_being_reserved_returns_it(monkeypatch, operation):
    """The reservation commits in its worker thread although the run is cancelled."""
    world = SocialWorld(monkeypatch, photos=1, items_per_photo=3)
    real_reserve = pipeline_mod.AISettingsService.reserve_usage
    reserving = asyncio.Event()

    async def slow_reserve(user_id, operation_type, db, count=1):
        if operation_type == operation:
            reserving.set()
            await asyncio.sleep(0.05)
        return await real_reserve(user_id, operation_type, db, count)

    monkeypatch.setattr(pipeline_mod.AISettingsService, "reserve_usage", staticmethod(slow_reserve))
    service = world.service()
    await service.schedule_job(service, "job-1")
    await asyncio.wait_for(reserving.wait(), 2)
    await service.cancel_job("job-1")
    assert world.quota == (
        {"extraction": 0} if operation == "extraction" else {"extraction": 1, "generation": 0}
    )


async def test_a_paused_import_resumes_only_when_the_next_photo_fits(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1, items_per_photo=5)
    world.limits = {"generation": 3}
    service = await _run(world)
    assert world.job["status"] == "paused_rate_limited"
    before = world.events()

    for _ in range(3):
        await service.get_status("job-1")
        await world.drained()
    assert world.events() == before

    world.limits = {"generation": 5}
    await service.get_status("job-1")
    await world.drained()
    assert world.photo(1)["status"] == "awaiting_review"
    assert world.extracted == ["https://ig/1.jpg"]
    assert world.quota["generation"] == 5


async def test_a_status_read_does_not_resume_a_run_that_is_still_pausing(monkeypatch):
    """The job is paused before the photo is back in the queue, so its size is
    not known yet and any quota left would look like enough."""
    world = SocialWorld(monkeypatch, photos=1, items_per_photo=5)
    world.limits = {"generation": 3}
    service = world.service()
    real_store = service._store_pending_extraction

    async def read_status_then_store(*args, **kwargs):
        assert world.job["status"] == "paused_rate_limited"
        await world.service().get_status("job-1")
        return await real_store(*args, **kwargs)

    monkeypatch.setattr(service, "_store_pending_extraction", read_status_then_store)
    await service.schedule_job(service, "job-1")
    await world.drained()
    assert world.job["status"] == "paused_rate_limited"
    assert len(world.events("rate_limit_paused")) == 1


async def test_two_status_reads_resume_a_paused_import_once(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1, job={"status": "paused_rate_limited"})
    resumed = await asyncio.gather(
        *(world.service()._try_resume_rate_limited_job("job-1") for _ in range(2))
    )
    assert sorted(resumed) == [False, True]
    await world.drained()


async def test_no_refund_after_the_counter_rolled_over(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1, items_per_photo=2)
    today = [date(2026, 1, 1)]
    monkeypatch.setattr(pipeline_mod, "utc_today", lambda: today[0])
    world.generation_error = _capacity_error()

    async def agent(user_id, db):
        today[0] = date(2026, 1, 2)
        return await real_agent(user_id, db)

    real_agent = pipeline_mod.get_image_generation_agent
    monkeypatch.setattr(pipeline_mod, "get_image_generation_agent", agent)
    await _process(world)

    assert world.photo(1)["status"] == "queued"
    assert world.quota == {"extraction": 1, "generation": 2}


@pytest.mark.parametrize("first", [["ok", "ok", "capacity"], ["ok", "error", "capacity"]])
async def test_a_resumed_photo_makes_the_missing_items_as_part_of_the_whole(monkeypatch, first):
    """With one item left, the generator must still not get the uncropped photo
    of three garments. A failed item is made again as well."""
    world = SocialWorld(monkeypatch, photos=1, items_per_photo=3)
    siblings, todo = [], [*first, "ok", "ok"]
    generator = await pipeline_mod.get_image_generation_agent()
    generate = generator.generate_product_image

    async def scripted(**kwargs):
        outcome = todo.pop(0)
        if outcome != "ok":
            raise capacity_error() if outcome == "capacity" else RuntimeError("bad prompt")
        return await generate(**kwargs)

    def reference(image, bbox, confidence, count):
        siblings.append(count)
        return None, "none"

    generator.generate_product_image = scripted
    monkeypatch.setattr(pipeline_mod, "resolve_product_reference_image", reference)
    await _process(world)
    await _process(world)

    assert siblings == [3] * (3 + 3 - first.count("ok"))
    assert [i["status"] for i in world.rows("items")] == ["generated"] * 3
    assert world.photo(1)["status"] == "awaiting_review"
    assert world.quota == {"extraction": 1, "generation": 3}


async def test_a_photo_with_every_item_made_is_delivered_without_quota(monkeypatch):
    """The run stopped between storing the items and delivering the photo."""
    world = SocialWorld(monkeypatch, photos=1)
    world.add_items(1, count=2)
    world.photo(1)["metadata"] = {
        "pending_extraction": {"items": [{"temp_id": f"seed-1-{i}"} for i in range(2)]}
    }
    world.limits = {"extraction": 0, "generation": 0}
    reserved = []
    real_reserve = AISettingsService.reserve_usage

    async def reserve(**kwargs):
        reserved.append(kwargs)
        return await real_reserve(**kwargs)

    monkeypatch.setattr(AISettingsService, "reserve_usage", staticmethod(reserve))
    await _process(world)
    assert reserved == [] and world.generated == []
    assert world.photo(1)["status"] == "awaiting_review"
    assert len(world.rows("items")) == 2


@given(outcomes=st.lists(st.sampled_from(["ok", "error", "capacity"]), min_size=1, max_size=5))
@settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
async def test_charge_equals_provider_calls_that_ran(outcomes):
    """One extraction, and one generation per call the provider answered. A
    capacity refusal requeues the photo, so everything not generated is free."""
    with pytest.MonkeyPatch.context() as patch:
        world = SocialWorld(patch, photos=1, items_per_photo=len(outcomes))
        todo = list(outcomes)

        class Scripted:
            async def generate_product_image(self, **kwargs):
                outcome = todo.pop(0)
                if outcome == "capacity":
                    raise _capacity_error()
                if outcome == "error":
                    raise RuntimeError("bad prompt")
                return type("Image", (), {"image_base64": "aGVsbG8="})()

        async def agent(user_id, db):
            return Scripted()

        patch.setattr(pipeline_mod, "get_image_generation_agent", agent)
        await _process(world)

        if "capacity" in outcomes:
            generated = outcomes[: outcomes.index("capacity")].count("ok")
        else:
            generated = len(outcomes)
        assert world.quota == {"extraction": 1, "generation": generated}


@pytest.mark.parametrize("outcome", ["empty", "error"])
async def test_embedding_reservation_is_returned_when_nothing_was_stored(monkeypatch, outcome):
    world = SocialWorld(monkeypatch, photos=1, statuses={1: "awaiting_review"})
    world.add_items(1)

    async def embed(item):
        if outcome == "error":
            raise RuntimeError("down")

    monkeypatch.setattr(pipeline_mod.AIService, "generate_item_embedding", staticmethod(embed))
    await world.service().approve_photo("job-1", "photo-1")
    await world.drained()
    assert world.quota == {"embedding": 0}


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------


async def test_saved_items_keep_their_source_photo(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1)
    service = await _run(world)
    await service.approve_photo("job-1", "photo-1")
    await world.drained()

    [saved] = world.db._rows_for("items")
    assert saved["source_image_url"] == "https://src/1.jpg"
    assert saved["source_image_storage_path"] == "sources/1.jpg"


async def test_source_reference_is_added_to_existing_item_metadata():
    from tests.utils.social_import_helpers import SocialDB

    db = SocialDB()
    [row] = await SocialImportJobStore.upsert_photo_items(
        db, job_id="job-1", photo_id="photo-1", user_id="user-1",
        items=[{"temp_id": "t", "metadata": {"k": 1}, "source_image_url": "u",
                "source_image_storage_path": "p"}],
    )
    assert row["metadata"] == {"k": 1, "source_image_url": "u", "source_image_storage_path": "p"}


EDITABLE = {SocialImportItemStatus.GENERATED, SocialImportItemStatus.EDITED}


@pytest.mark.parametrize("status", list(SocialImportItemStatus))
async def test_exhaustive_item_edit_table(monkeypatch, status):
    world = SocialWorld(monkeypatch, photos=1, statuses={1: "awaiting_review"})
    world.add_items(1, status=status.value)
    before = dict(world.rows("items")[0])
    edit = world.service().patch_item("job-1", "photo-1", "item-1-0", {"name": "New"})

    if status in EDITABLE:
        assert (await edit)["name"] == "New"
        assert world.rows("items")[0]["status"] == "edited"
    elif status is SocialImportItemStatus.FAILED:
        # Installed mobile apps offer this edit; the item stays failed.
        assert (await edit)["name"] == "New"
        assert world.rows("items")[0]["status"] == "failed"
        await world.service().approve_photo("job-1", "photo-1")
        await world.drained()
        assert world.saved == []
    else:
        with pytest.raises(SocialImportPhotoStateError):
            await edit
        assert world.rows("items")[0] == before


async def test_editing_a_missing_item_is_not_found(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1)
    assert await world.service().patch_item("job-1", "photo-1", "nope", {"name": "x"}) is None


async def test_an_edit_during_the_approval_is_refused_not_lost(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1, statuses={1: "awaiting_review"})
    world.add_items(1)
    service = world.service()
    saving, go = asyncio.Event(), asyncio.Event()
    real_save = service._save_item_from_social_item

    async def slow_save(item):
        saving.set()
        await go.wait()
        return await real_save(item)

    monkeypatch.setattr(service, "_save_item_from_social_item", slow_save)
    approval = asyncio.create_task(service.approve_photo("job-1", "photo-1"))
    await saving.wait()
    edit = asyncio.create_task(service.patch_item("job-1", "photo-1", "item-1-0", {"name": "New"}))
    await asyncio.sleep(0.02)
    go.set()
    await approval
    with pytest.raises(SocialImportPhotoStateError):
        await edit
    assert world.rows("items")[0]["status"] == "saved"
    await world.drained()


@pytest.mark.parametrize("reviewed", [False, True])
async def test_an_error_after_delivery_does_not_fail_the_photo(monkeypatch, reviewed):
    world = SocialWorld(monkeypatch, photos=1)
    service = world.service()
    calls = []

    async def failing_sync(job_id):
        calls.append(job_id)
        if len(calls) == 1:
            if reviewed:
                world.photo(1)["status"] = "approved"
            raise ConnectionError("db down")

    monkeypatch.setattr(service, "_sync_job_counters", failing_sync)
    await service.schedule_job(service, "job-1")
    await world.drained()

    assert world.photo(1)["status"] == ("approved" if reviewed else "awaiting_review")
    assert world.events("photo_failed") == []


async def test_an_error_while_announcing_a_delivered_photo_does_not_fail_it(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1)
    real_publish = SocialImportEventService.publish

    async def publish(db, *, event_type, **kwargs):
        if event_type == "photo_ready_for_review":
            raise ConnectionError("db down")
        return await real_publish(db, event_type=event_type, **kwargs)

    monkeypatch.setattr(SocialImportEventService, "publish", staticmethod(publish))
    await _process(world)
    assert world.photo(1)["status"] == "awaiting_review"
    assert world.events("photo_failed") == []


# ---------------------------------------------------------------------------
# Shared limits
# ---------------------------------------------------------------------------


async def test_cropping_runs_off_the_event_loop(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1)
    threads = []

    def crop(image, bbox, confidence, siblings):
        threads.append(threading.current_thread())
        return None, "none"

    monkeypatch.setattr(pipeline_mod, "resolve_product_reference_image", crop)
    await _process(world)
    assert threads and threading.main_thread() not in threads


async def test_extraction_shares_the_batch_extraction_limit(monkeypatch):
    world = SocialWorld(monkeypatch, photos=1)
    held = 0
    while not EXTRACTION_SEMAPHORE.locked():
        await EXTRACTION_SEMAPHORE.acquire()
        held += 1
    processing = asyncio.create_task(_process(world))
    try:
        await asyncio.sleep(0.05)
        assert world.extracted == []
    finally:
        for _ in range(held):
            EXTRACTION_SEMAPHORE.release()
        await processing
    assert world.extracted == ["https://ig/1.jpg"]
