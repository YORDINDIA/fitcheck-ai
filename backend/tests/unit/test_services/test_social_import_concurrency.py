"""Reviews, sign-in and cancel while an import run is in flight.

Drives the real pipeline, job store and event service over an in-memory
database; only the providers, storage and quota are fakes.
"""

from __future__ import annotations

import asyncio
import itertools
from collections import Counter
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from weakref import WeakValueDictionary

import pytest
import pytest_asyncio
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from app.core.exceptions import (
    ServiceError,
    SocialImportPhotoStateError,
    StorageServiceError,
)
from app.models.social_import import SocialImportJobStatus, SocialImportPhotoStatus
from app.services import social_import_pipeline_service as pipeline_mod
from app.services.social_auth_service import SocialAuthService
from app.services.social_import_job_store import TERMINAL_JOB_STATUSES, SocialImportJobStore
from app.services.social_import_pipeline_service import SocialImportPipelineService
from app.services.social_scraper_service import SocialScraperService
from app.services.storage_service import StorageService

from tests.utils.social_import_helpers import (
    SocialWorld,
    _noop_async,
    capacity_error,
    make_discovery_result,
)

pytestmark = pytest.mark.asyncio



def in_time(coro):
    """Fail instead of hanging: a parked provider call never returns by itself."""
    return asyncio.wait_for(coro, 2)


@pytest.fixture(autouse=True)
def _encryption_key(monkeypatch):
    monkeypatch.setattr(
        SocialAuthService, "encrypt_session_payload", staticmethod(lambda payload: dict(payload))
    )
    monkeypatch.setattr(
        SocialAuthService, "decrypt_session_payload", staticmethod(lambda blob: dict(blob))
    )


@pytest_asyncio.fixture
async def world(monkeypatch):
    world = SocialWorld(monkeypatch)
    yield world
    await SocialImportPipelineService.cancel_scheduled_job("job-1")


async def _park_on(world, n):
    """Start the import and wait until photo ``n`` is held in extraction."""
    world.gates[f"https://ig/{n}.jpg"] = asyncio.Event()
    service = world.service()
    await service.schedule_job(service, "job-1")
    await world.until(lambda: f"https://ig/{n}.jpg" in world.extracted)
    return service


async def test_cancel_stops_a_run_parked_in_a_provider_call(world):
    service = await _park_on(world, 2)
    await SocialAuthService.store_scraper_session(
        world.db, job_id="job-1", user_id="user-1", username="u", password="p", otp_code=None
    )

    assert await in_time(service.cancel_job("job-1")) is True

    assert world.job["status"] == "cancelled"
    assert world.photo(2)["status"] == _ACTIVE  # not offered to anyone again
    assert "job-1" not in SocialImportPipelineService._tasks
    assert world.generated and len(world.generated) == 1  # photo 1 only
    assert world.temp == world.sources == set()
    assert world.quota == {"extraction": 2, "generation": 1}
    assert world.rows("auth_sessions") == []
    assert world.events()[-1] == "job_cancelled"


@pytest.mark.parametrize("action", ["approve", "reject"])
async def test_review_does_not_wait_for_the_photo_being_processed(world, action):
    service = await _park_on(world, 2)

    review = service.approve_photo if action == "approve" else service.reject_photo
    await in_time(review("job-1", "photo-1"))
    assert world.photo(1)["status"] == ("approved" if action == "approve" else "rejected")
    assert world.photo(2)["status"] == "processing"

    # Photo 2 fills the freed review slot when it is done, photo 3 follows.
    world.gates["https://ig/2.jpg"].set()
    await world.drained()
    assert world.photo(1)["status"] == ("approved" if action == "approve" else "rejected")
    assert world.photo(2)["status"] == "awaiting_review"
    assert world.photo(3)["status"] == "buffered_ready"
    assert sorted(world.extracted) == [f"https://ig/{n}.jpg" for n in (1, 2, 3)]
    assert len(world.saved) == (1 if action == "approve" else 0)


async def test_two_approvals_of_one_photo_save_it_once(world):
    service = await _park_on(world, 2)

    results = await in_time(
        asyncio.gather(
            service.approve_photo("job-1", "photo-1"),
            world.service().approve_photo("job-1", "photo-1"),
            return_exceptions=True,
        )
    )

    assert sum(isinstance(r, SocialImportPhotoStateError) for r in results) == 1
    assert len(world.db._rows_for("items")) == 1


async def test_approval_while_the_run_is_ending_is_not_lost(world, monkeypatch):
    """The run has read that both review slots are full and is about to stop. An
    approval frees one just then; the queued photo must still be processed."""
    service = world.service()
    real_slots = SocialImportJobStore.get_slots
    approvals = []

    async def slots_then_pause(db, **scope):
        slots = await real_slots(db, **scope)
        run = asyncio.current_task() is SocialImportPipelineService._tasks.get("job-1")
        if run and slots["awaiting"] and slots["buffered"] and not approvals:
            approvals.append(
                asyncio.create_task(world.service().approve_photo("job-1", "photo-1"))
            )
            await asyncio.sleep(0.05)
        return slots

    monkeypatch.setattr(SocialImportJobStore, "get_slots", staticmethod(slots_then_pause))
    await service.schedule_job(service, "job-1")

    await world.until(lambda: world.photo(3)["status"] == "buffered_ready")
    assert (await approvals[0])["saved_count"] == 1
    assert world.extracted == [f"https://ig/{n}.jpg" for n in (1, 2, 3)]


async def test_an_approval_while_the_run_cleans_up_starts_a_new_run(world, monkeypatch):
    first, cleaning, go = world.service(), asyncio.Event(), asyncio.Event()

    async def slow_check(job_id):
        cleaning.set()
        await go.wait()

    monkeypatch.setattr(first, "_clean_up_if_cancelled", slow_check)
    await first.schedule_job(first, "job-1")
    await in_time(cleaning.wait())
    await in_time(world.service().approve_photo("job-1", "photo-1"))
    go.set()
    await world.drained()
    assert world.photo(3)["status"] == _BUFFER


@pytest.mark.parametrize("error", [asyncio.CancelledError, ValueError])
async def test_a_failing_clean_up_does_not_hide_how_the_run_ended(world, monkeypatch, error):
    service = world.service()

    async def broken(*args, **kwargs):
        raise ConnectionError("db down")

    async def end(job_id):
        monkeypatch.setattr(SocialImportJobStore, "get_job", staticmethod(broken))
        raise error()

    monkeypatch.setattr(service, "_run", end)
    with pytest.raises(error):
        await service.run("job-1")


async def test_a_photo_is_announced_before_it_can_be_reviewed(world, monkeypatch):
    """The status is written before the event. A poll can show the photo in
    between; reviewing it then must not put "ready" after "approved"."""
    service = world.service()
    real = SocialImportJobStore.get_photo_with_items
    approvals = []

    async def pause_after_the_status_write(db, **kwargs):
        if not approvals:
            approvals.append(
                asyncio.create_task(world.service().approve_photo("job-1", "photo-1"))
            )
            await asyncio.sleep(0.05)
        return await real(db, **kwargs)

    monkeypatch.setattr(
        SocialImportJobStore, "get_photo_with_items", staticmethod(pause_after_the_status_write)
    )
    await service.schedule_job(service, "job-1")
    await world.until(lambda: approvals and approvals[0].done())
    await world.drained()

    events = [
        e["event_type"]
        for e in world.rows("events")
        if (e["payload"].get("photo") or {}).get("id") == "photo-1"
        or (e["event_type"], e["payload"].get("photo_id")) == ("photo_approved", "photo-1")
    ]
    assert events == ["photo_ready_for_review", "photo_approved"]


async def test_cancel_returns_only_after_the_run_has_stopped_writing(world, monkeypatch):
    """The upload runs in a worker thread that cancelling the task cannot stop."""
    uploading = asyncio.Event()
    real_upload = StorageService.upload_temp_generated_image

    async def slow_upload(**kwargs):
        uploading.set()
        await asyncio.sleep(0.1)
        return await real_upload(**kwargs)

    monkeypatch.setattr(StorageService, "upload_temp_generated_image", staticmethod(slow_upload))
    service = world.service()
    await service.schedule_job(service, "job-1")
    run = SocialImportPipelineService._tasks["job-1"]
    await in_time(uploading.wait())

    assert await in_time(service.cancel_job("job-1")) is True

    assert run.done()
    assert world.temp == world.sources == set()
    assert world.events()[-1] == "job_cancelled"


@pytest.mark.parametrize("age_minutes, takes_over", [(1, False), (11, True), (None, True)])
async def test_only_an_abandoned_photo_is_taken_over(world, age_minutes, takes_over):
    """Two instances share the job while a deploy overlaps them. The other one is
    still working on photo 2 when the user approves photo 1 here."""
    world.photo(1)["status"] = _REVIEW
    world.photo(2)["status"] = _ACTIVE
    world.photo(2)["processing_started_at"] = (
        None
        if age_minutes is None
        else (datetime.now(timezone.utc) - timedelta(minutes=age_minutes)).isoformat()
    )
    world.add_items(1)

    await world.service().approve_photo("job-1", "photo-1")
    await world.drained()

    assert ("https://ig/2.jpg" in world.extracted) is takes_over
    if not takes_over:
        assert world.extracted == []


@pytest.mark.parametrize("during", ["extraction", "claim"])
async def test_a_shutdown_hands_the_photo_to_the_next_server(world, monkeypatch, during):
    """A deploy cancels the run, not the import."""
    if during == "extraction":
        await _park_on(world, 2)
    else:
        real_claim = SocialImportJobStore.claim_next_queued_photo
        claiming = asyncio.Event()

        async def slow_claim(db, **scope):
            if world.photo(1)["status"] != _REVIEW:
                return await real_claim(db, **scope)
            row = await real_claim(db, **scope)
            claiming.set()
            await asyncio.sleep(0.02)
            return row

        monkeypatch.setattr(
            SocialImportJobStore, "claim_next_queued_photo", staticmethod(slow_claim)
        )
        service = world.service()
        await service.schedule_job(service, "job-1")
        await in_time(claiming.wait())
        monkeypatch.setattr(
            SocialImportJobStore, "claim_next_queued_photo", staticmethod(real_claim)
        )
    run = SocialImportPipelineService._tasks.pop("job-1")
    run.cancel()
    await asyncio.wait({run})
    assert run.cancelled()
    assert world.photo(2)["status"] == "queued"
    assert world.photo(2).get("processing_started_at") is None
    assert world.job["status"] == "processing"

    world.gates.clear()
    await in_time(world.service().approve_photo("job-1", "photo-1"))
    await world.drained()
    assert world.photo(2)["status"] == _REVIEW


class OtherServer(SocialImportPipelineService):
    """The same code in another process: it shares the database, not the locks."""

    _locks = WeakValueDictionary()
    _tasks = {}


@pytest.mark.parametrize("servers", [1, 2])
async def test_a_handed_back_import_restarts_on_the_next_status_read(world, servers):
    """Not only once the job row is 10 minutes old. Of two servers that are
    polled at once, one gets each photo."""
    await _park_on(world, 1)
    run = SocialImportPipelineService._tasks.pop("job-1")
    run.cancel()
    await asyncio.wait({run})
    world.gates.clear()
    world.extracted.clear()
    world.job["updated_at"] = datetime.now(timezone.utc).isoformat()

    polled = (world.service(), OtherServer(user_id="user-1", db=world.db))[:servers]
    await in_time(asyncio.gather(*(s.get_status("job-1") for s in polled)))
    await world.drained()
    await asyncio.gather(*OtherServer._tasks.values())

    assert world.photo(1)["status"] == _REVIEW
    assert len(world.extracted) == len(set(world.extracted)) >= 2
    assert len(world.rows("items")) == len(world.extracted)


@pytest.mark.parametrize("ending", ["shutdown", "crash"])
@pytest.mark.parametrize("step", ["get_image_generation_agent", "get_slots"])
async def test_a_photo_is_extracted_and_its_items_made_once(monkeypatch, step, ending):
    """A run that stops after the extraction, up to just before the delivery."""
    world = SocialWorld(monkeypatch, photos=1, items_per_photo=2)
    reached = asyncio.Event()

    async def park(*args, **kwargs):
        reached.set()
        await asyncio.Event().wait()

    with monkeypatch.context() as patch:
        if step == "get_slots":
            real_slots = SocialImportJobStore.get_slots

            async def park_after_the_items(db, **scope):
                return await (park() if world.rows("items") else real_slots(db, **scope))

            patch.setattr(SocialImportJobStore, step, staticmethod(park_after_the_items))
        else:
            patch.setattr(pipeline_mod, step, park)
        if ending == "crash":
            patch.setattr(SocialImportPipelineService, "_hand_back", _noop_async)
        service = world.service()
        await service.schedule_job(service, "job-1")
        await in_time(reached.wait())
        run = SocialImportPipelineService._tasks.pop("job-1")
        run.cancel()
        await asyncio.wait({run})
    if ending == "crash":
        assert world.photo(1)["status"] == _ACTIVE
        world.photo(1)["processing_started_at"] = "2026-01-01T00:00:00+00:00"
    # Temp ids are random: a second extraction would add the items again.
    service = world.service()
    await service.schedule_job(service, "job-1")
    await world.drained()

    assert world.photo(1)["status"] == _REVIEW
    assert "pending_extraction" not in world.photo(1)["metadata"]
    assert len(world.extracted) == 1 and len(world.generated) == 2
    assert len(world.rows("items")) == len(world.temp) == 2
    assert world.quota == {"extraction": 1, "generation": 2}


async def test_items_stored_while_the_run_is_stopped_keep_their_images(world, monkeypatch):
    """The insert goes on in its worker thread; its rows are used by the next run."""
    storing = asyncio.Event()
    real_upsert = SocialImportJobStore.upsert_photo_items

    async def slow_upsert(db, **kwargs):
        async def write():
            await asyncio.sleep(0.05)
            return await real_upsert(db, **kwargs)

        storing.set()
        return await asyncio.shield(asyncio.ensure_future(write()))

    with monkeypatch.context() as patch:
        patch.setattr(SocialImportJobStore, "upsert_photo_items", staticmethod(slow_upsert))
        service = world.service()
        await service.schedule_job(service, "job-1")
        await in_time(storing.wait())
        run = SocialImportPipelineService._tasks.pop("job-1")
        run.cancel()
        await asyncio.wait({run})
        await asyncio.sleep(0.1)
    await world.service().get_status("job-1")
    await world.drained()
    paths = {i["generated_storage_path"] for i in world.rows("items")}
    assert world.photo(1)["status"] == _REVIEW
    assert len(paths) == 2 and paths == world.temp


async def _run_with_stops(stops, items):
    """Shut the run down after so many loop turns each, then let one finish.
    Returns whether every stop came before the run had ended by itself."""
    with pytest.MonkeyPatch.context() as patch:

        async def inline(fn, *args, **kwargs):
            await asyncio.sleep(0)
            return fn(*args, **kwargs)

        # No real threads: a stop must land at the same step on every run.
        patch.setattr(asyncio, "to_thread", inline)
        patch.setattr(pipeline_mod, "run_image_op", inline)
        world = SocialWorld(patch, photos=1, items_per_photo=items)
        all_stopped = True
        for turns in stops:
            service = world.service()
            await service.schedule_job(service, "job-1")
            run = SocialImportPipelineService._tasks["job-1"]
            for _ in range(turns):
                await asyncio.sleep(0)
            run.cancel()
            await asyncio.wait({run})
            all_stopped = all_stopped and run.cancelled()
        service = world.service()
        await service.schedule_job(service, "job-1")
        await world.drained()

        assert world.photo(1)["status"] == _REVIEW
        assert len(world.rows("items")) == items
        assert world.temp == {i["generated_storage_path"] for i in world.rows("items")}
        # Every provider call is charged once, and nothing else is.
        assert world.quota == {
            "extraction": len(world.extracted), "generation": len(world.generated)
        }
        return all_stopped


async def test_a_run_stopped_at_any_point_delivers_each_item_once():
    """Exhaustive: one stop after every number of loop turns."""
    turns = 0
    while await _run_with_stops([turns], items=2):
        turns += 1
    assert turns > 50


@given(stops=st.lists(st.integers(0, 150), min_size=2, max_size=4), items=st.integers(1, 3))
@settings(max_examples=60, deadline=None)
async def test_a_run_stopped_several_times_delivers_each_item_once(stops, items):
    await _run_with_stops(stops, items)


@pytest.mark.parametrize("item", [0, 1, 2])
@pytest.mark.parametrize("ending", ["capacity", "database"])
async def test_a_cancel_on_another_server_leaves_nothing_however_the_run_ends(
    monkeypatch, item, ending
):
    """The cancel arrives during the extraction (0) or while an item is made,
    and then the run breaks off."""
    world = SocialWorld(monkeypatch, photos=2, items_per_photo=2)
    service, other = world.service(), OtherServer(user_id="user-1", db=world.db)
    world.gates["https://ig/1.jpg"] = asyncio.Event()

    async def broken(*args, **kwargs):
        raise ConnectionError("db down")

    class Agent:
        calls = 0

        async def generate_product_image(self, **kwargs):
            self.calls += 1
            if self.calls == max(item, 1):
                if item:
                    await other.cancel_job("job-1")
                if ending == "capacity":
                    raise capacity_error()
                monkeypatch.setattr(SocialImportJobStore, "update_photo", staticmethod(broken))
            return SimpleNamespace(image_base64="aGVsbG8=")

    agent = Agent()

    async def get_agent(user_id, db):
        return agent

    retries = []

    async def retry(job_id, delay):
        retries.append(job_id)

    monkeypatch.setattr(pipeline_mod, "get_image_generation_agent", get_agent)
    monkeypatch.setattr(service, "_schedule_capacity_retry", retry)
    await service.schedule_job(service, "job-1")
    run = service._tasks["job-1"]
    await world.until(lambda: world.extracted)
    if item == 0:
        await other.cancel_job("job-1")
    world.gates["https://ig/1.jpg"].set()
    await in_time(asyncio.wait({run}))

    assert world.job["status"] == "cancelled"
    assert world.temp == world.sources == set()
    assert retries == [] and "capacity_retry_attempts" not in world.job["metadata"]
    later = world.rows("events")[world.events().index("job_cancelled") + 1:]
    assert [e for e in later if e["payload"].get("status")] == []


async def test_a_status_read_does_not_cut_the_capacity_backoff_short(world):
    """The retry is a sleeping timer, so no run is live meanwhile."""
    world.job["metadata"] = {"capacity_retry_attempts": 1}
    await world.service().get_status("job-1")
    await world.drained()
    assert world.extracted == []


@pytest.mark.parametrize("status", list(SocialImportJobStatus))
@pytest.mark.parametrize("discovered", [True, False])
async def test_a_status_read_starts_a_run_exactly_when_nobody_can_be_at_work(
    monkeypatch, status, discovered
):
    """Exhaustive: job status x first three photos, no live run here."""
    started = []

    async def schedule(cls, service, job_id):
        started.append(job_id)

    monkeypatch.setattr(SocialImportPipelineService, "schedule_job", classmethod(schedule))
    monkeypatch.setattr(
        SocialImportPipelineService, "_try_resume_rate_limited_job", _not_resumed
    )
    for photos in itertools.product((_REVIEW, _BUFFER, _QUEUED, _ACTIVE, _DONE), repeat=3):
        started.clear()
        world = SocialWorld(
            monkeypatch,
            statuses=dict(enumerate(photos, start=1)),
            job={
                "status": status.value,
                "discovery_completed": discovered,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        await world.service().get_status("job-1")
        work_left = _REVIEW not in photos or (_BUFFER not in photos and _QUEUED in photos)
        expected = (
            status is SocialImportJobStatus.PROCESSING
            and discovered
            and _ACTIVE not in photos
            and work_left
        )
        assert bool(started) is expected, photos
        assert [p["status"] for p in world.rows("photos")] == list(photos)


async def _not_resumed(self, job_id):
    return False


async def test_one_of_two_takers_gets_the_abandoned_photo(world):
    world.photo(1).update(status=_ACTIVE, processing_started_at="2026-01-01T00:00:00+00:00")
    seen = dict(world.photo(1))
    takes = [
        await SocialImportJobStore.take_over_photo(
            world.db, photo=seen, user_id="user-1", started_before=datetime.now(timezone.utc)
        )
        for _ in range(2)
    ]
    assert [take is not None for take in takes] == [True, False]


async def test_cancel_during_an_approval_keeps_what_was_saved(world, monkeypatch):
    service = await _park_on(world, 2)
    saving, go = asyncio.Event(), asyncio.Event()
    real_save = SocialImportPipelineService._save_item_from_social_item

    async def slow_save(self, item):
        saving.set()
        await go.wait()
        return await real_save(self, item)

    monkeypatch.setattr(SocialImportPipelineService, "_save_item_from_social_item", slow_save)
    approval = asyncio.create_task(service.approve_photo("job-1", "photo-1"))
    await in_time(saving.wait())
    cancel = asyncio.create_task(service.cancel_job("job-1"))
    # The running provider call is stopped at once, before the approval ends.
    await world.until(lambda: "job-1" not in SocialImportPipelineService._tasks)
    assert world.job["status"] == "cancelled"
    go.set()

    assert (await approval)["saved_count"] == 1
    assert await cancel is True
    await world.drained()
    assert world.photo(1)["status"] == "approved"
    assert len(world.saved) == 1 and world.temp == set()
    assert world.job["status"] == "cancelled"
    assert world.events()[-1] == "job_cancelled"


async def test_review_of_a_cancelled_import_is_refused(world):
    service = await _park_on(world, 2)
    await in_time(service.cancel_job("job-1"))
    for review in (service.approve_photo, service.reject_photo):
        with pytest.raises(SocialImportPhotoStateError):
            await in_time(review("job-1", "photo-1"))
    assert world.photo(1)["status"] == "awaiting_review"
    assert world.saved == []


async def _park_discovery(world, monkeypatch, results):
    """Park the first discovery call; each call pops the next result."""
    world.job.update(discovery_completed=False, status="created")
    world.rows("photos").clear()
    started, go, sessions = asyncio.Event(), asyncio.Event(), []

    async def discover(*, auth_session, **kwargs):
        sessions.append(((auth_session or {}).get("session_payload") or {}).get("username"))
        if len(sessions) == 1:
            started.set()
            await go.wait()
        return results.pop(0)

    monkeypatch.setattr(SocialScraperService, "discover_profile_photos", staticmethod(discover))
    service = world.service()
    await service.schedule_job(service, "job-1")
    await started.wait()
    return service, go, sessions


async def test_sign_in_during_discovery_returns_at_once_and_is_used(world, monkeypatch):
    needs_auth = make_discovery_result(requires_auth=True, metadata={"reason": "login"})
    service, go, sessions = await _park_discovery(
        world, monkeypatch, [needs_auth, make_discovery_result()]
    )

    await in_time(service.accept_auth("job-1", "scraper", {"username": "new", "password": "p"}))
    go.set()
    await world.drained()

    assert sessions == [None, "new"]
    assert world.job["status"] == "completed"
    assert world.events("auth_required") == []


async def test_running_discovery_does_not_put_old_credentials_back(world, monkeypatch):
    await SocialAuthService.store_scraper_session(
        world.db, job_id="job-1", user_id="user-1", username="old", password="p",
        otp_code=None, sessionid="cookie",
    )
    needs_auth = make_discovery_result(requires_auth=True, metadata={"reason": "login"})
    service, go, sessions = await _park_discovery(
        world, monkeypatch, [needs_auth, needs_auth]
    )
    await in_time(service.accept_auth("job-1", "scraper", {"username": "new", "password": "p"}))
    go.set()
    await world.drained()

    assert sessions == ["old", "new"]
    [row] = world.rows("auth_sessions")
    assert row["encrypted_session_blob"]["username"] == "new"
    assert world.job["status"] == "awaiting_auth"


async def test_cancel_during_a_credential_write_leaves_none_behind(world, monkeypatch):
    """The write runs in a worker thread that cancelling the task cannot stop."""
    await SocialAuthService.store_scraper_session(
        world.db, job_id="job-1", user_id="user-1", username="u", password="p",
        otp_code=None, sessionid="cookie",
    )
    service, go, _ = await _park_discovery(world, monkeypatch, [make_discovery_result()])
    real_store = SocialAuthService.store_scraper_session
    writing = asyncio.Event()

    async def slow_store(db, **kwargs):
        async def write():
            await asyncio.sleep(0.05)
            return await real_store(db, **kwargs)

        writing.set()
        return await asyncio.shield(asyncio.ensure_future(write()))

    monkeypatch.setattr(SocialAuthService, "store_scraper_session", staticmethod(slow_store))
    go.set()
    await in_time(writing.wait())
    assert await in_time(service.cancel_job("job-1")) is True
    await asyncio.sleep(0.1)
    assert world.rows("auth_sessions") == []


def _age(world, minutes=30):
    world.job["updated_at"] = (
        datetime.now(timezone.utc) - timedelta(minutes=minutes)
    ).isoformat()


async def test_stale_recovery_leaves_a_live_run_alone(world):
    service = await _park_on(world, 1)
    _age(world)

    status = await service.get_status("job-1")

    assert status["processing_photo"]["id"] == "photo-1"
    assert world.photo(1)["status"] == "processing"
    assert world.extracted == ["https://ig/1.jpg"]


_REVIEW = SocialImportPhotoStatus.AWAITING_REVIEW.value
_BUFFER = SocialImportPhotoStatus.BUFFERED_READY.value
_QUEUED = SocialImportPhotoStatus.QUEUED.value
_ACTIVE = SocialImportPhotoStatus.PROCESSING.value
_DONE = SocialImportPhotoStatus.APPROVED.value


@pytest.mark.parametrize(
    "photos, recovers",
    [
        ((_REVIEW, _DONE, _DONE), False),
        ((_REVIEW, _BUFFER, _QUEUED), False),
        ((_REVIEW, _BUFFER, _ACTIVE), True),
        ((_REVIEW, _QUEUED, _QUEUED), True),
        ((_REVIEW, _ACTIVE, _QUEUED), True),
        ((_DONE, _BUFFER, _QUEUED), True),
        ((_DONE, _QUEUED, _QUEUED), True),
        ((_DONE, _DONE, _DONE), True),
    ],
)
async def test_stale_recovery_only_restarts_interrupted_work(monkeypatch, photos, recovers):
    world = SocialWorld(monkeypatch, statuses=dict(enumerate(photos, start=1)))
    _age(world)

    await world.service().get_status("job-1")
    await world.drained()

    messages = [e["payload"].get("message") or "" for e in world.rows("events")]
    assert any("interrupted" in m for m in messages) is recovers


@pytest.mark.parametrize(
    "event, when", [("pause", "checked"), ("claim", "checked"), ("claim", "recovering")]
)
async def test_a_recovery_leaves_alone_what_another_server_just_did(
    world, monkeypatch, event, when
):
    """The other server acts after the check that found nobody at work, or even
    after the second check under the lock."""
    world.job["updated_at"] = datetime.now(timezone.utc).isoformat()
    service = world.service()
    owner, name = {
        "checked": (service, "_nobody_works_on"), "recovering": (SocialImportJobStore, "update_job")
    }[when]
    real = getattr(owner, name)
    acted = []

    async def with_the_other_server(*args, **kwargs):
        found = await real(*args, **kwargs)
        if not acted:
            acted.append(found)
            if event == "pause":
                world.job["status"] = "paused_rate_limited"
            else:
                await SocialImportJobStore.claim_next_queued_photo(
                    world.db, job_id="job-1", user_id="user-1"
                )
        return found

    monkeypatch.setattr(owner, name, with_the_other_server)
    recovered = await service._recover_stale_job_if_needed(dict(world.job))
    await world.drained()

    assert acted[0]  # it would have recovered the job
    assert recovered is (when == "recovering")
    if event == "pause":
        assert world.job["status"] == "paused_rate_limited"
    else:
        assert world.photo(1)["status"] == _ACTIVE
        assert world.photo(1).get("error_message") is None
    assert world.extracted == []


@pytest.mark.parametrize("start", list(SocialImportJobStatus))
async def test_exhaustive_job_transitions(monkeypatch, start):
    """Every status against every event: finished jobs never change, and each
    live job ends where the table says."""
    terminal = start in TERMINAL_JOB_STATUSES
    paused = SocialImportJobStatus.PAUSED_RATE_LIMITED
    awaiting = SocialImportJobStatus.AWAITING_AUTH
    processing = SocialImportJobStatus.PROCESSING

    async def refused(coro):
        try:
            return await coro
        except Exception:
            return None

    async def fail(service):
        async def boom(self, job_id):
            raise RuntimeError("boom")

        with monkeypatch.context() as patch:
            patch.setattr(SocialImportPipelineService, "_run_queue", boom)
            await service.run("job-1")

    auth = {"username": "u", "password": "p"}
    # start -> status after the event, when the job is live
    table = {
        "run": lambda: start if start is awaiting else SocialImportJobStatus.COMPLETED,
        "fail": lambda: start if start is awaiting else SocialImportJobStatus.FAILED,
        "cancel": lambda: SocialImportJobStatus.CANCELLED,
        "pause": lambda: paused,
        "auth": lambda: processing if start is awaiting else start,
        "resume": lambda: processing if start is paused else start,
        "complete": lambda: SocialImportJobStatus.COMPLETED,
    }

    async def fake_schedule(cls, service, job_id):
        return None

    for event, expected in table.items():
        world = SocialWorld(monkeypatch, photos=0, job={"status": start.value})
        service = world.service()
        with monkeypatch.context() as patch:
            patch.setattr(
                SocialImportPipelineService, "schedule_job", classmethod(fake_schedule)
            )
            patch.setattr(
                "app.services.social_import_pipeline_service.AISettingsService.check_rate_limit",
                staticmethod(_allowed),
            )
            await {
                "run": lambda: service.run("job-1"),
                "fail": lambda: fail(service),
                "cancel": lambda: service.cancel_job("job-1"),
                "pause": lambda: service._pause_for_rate_limit("job-1", "extraction"),
                "auth": lambda: refused(service.accept_auth("job-1", "scraper", auth)),
                "resume": lambda: service._try_resume_rate_limited_job("job-1"),
                "complete": lambda: service._complete_job("job-1"),
            }[event]()
        want = start if terminal else expected()
        assert (event, world.job["status"]) == (event, want.value)
        if terminal:
            assert world.events("job_completed", "job_failed", "job_cancelled") == []
            assert world.rows("auth_sessions") == []


async def _allowed(**kwargs):
    return {"allowed": True}


@given(
    photos=st.integers(1, 4),
    steps=st.lists(
        st.tuples(st.sampled_from(["approve", "reject", "status", "cancel"]), st.integers(0, 40)),
        max_size=8,
    ),
)
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
async def test_any_interleaving_processes_and_saves_each_photo_once(photos, steps):
    """Reviews, polls and cancels land after an arbitrary number of loop turns."""
    with pytest.MonkeyPatch.context() as patch:

        async def inline(fn, *args, **kwargs):
            await asyncio.sleep(0)
            return fn(*args, **kwargs)

        patch.setattr(asyncio, "to_thread", inline)
        world = SocialWorld(patch, photos=photos)
        service = world.service()
        await service.schedule_job(service, "job-1")
        cancelled = False
        reviews = {}

        async def review(kind):
            photo = next((p for p in world.rows("photos") if p["status"] == _REVIEW), None)
            if photo is None:
                return
            call = service.approve_photo if kind == "approve" else service.reject_photo
            try:
                await call("job-1", photo["id"])
                reviews[photo["id"]] = "approved" if kind == "approve" else "rejected"
            except SocialImportPhotoStateError:
                pass

        pending = []
        for kind, turns in steps:
            for _ in range(turns):
                await asyncio.sleep(0)
            if kind == "status":
                pending.append(asyncio.create_task(service.get_status("job-1")))
            elif kind == "cancel":
                cancelled = await service.cancel_job("job-1") or cancelled
            else:
                pending.append(asyncio.create_task(review(kind)))
        await asyncio.gather(*pending)

        # The user reviews whatever is left; a healthy import then completes.
        for _ in range(photos + 1):
            await world.drained()
            await review("approve")
        await world.drained()

        assert world.job["status"] == ("cancelled" if cancelled else "completed")
        assert len(world.extracted) == len(set(world.extracted))
        final = {p["id"]: p["status"] for p in world.rows("photos")}
        assert {k: final[k] for k in reviews} == reviews
        approved = sum(1 for s in final.values() if s == "approved")
        assert len(world.saved) == len(world.db._rows_for("items")) == approved
        assert world.temp == set()
        assert world.sources == {
            f"sources/{k.split('-')[1]}.jpg" for k, s in final.items() if s == "approved"
        }
        # Charged for exactly the provider calls that were started.
        assert world.quota.get("extraction", 0) == len(world.extracted)
        assert world.quota.get("generation", 0) == len(world.generated)
        assert world.events("job_completed", "job_cancelled", "job_failed") == [
            "job_cancelled" if cancelled else "job_completed"
        ]
        assert world.events()[-1] in ("job_completed", "job_cancelled")


_STEPS = ["status", "approve", "reject", "shutdown", "storage_error", "quota_error", "cancel"]


@given(
    photos=st.integers(1, 4),
    steps=st.lists(
        st.tuples(st.sampled_from(_STEPS), st.booleans(), st.integers(0, 60)), max_size=12
    ),
)
@example(
    photos=1,
    steps=[
        ("status", False, 0), ("approve", True, 55), ("reject", False, 0), ("storage_error", False, 0)
    ],
)
@example(photos=1, steps=[("status", True, 0), ("cancel", False, 11)])
@example(
    photos=2,
    steps=[("status", True, 0), ("status", False, 4), ("cancel", False, 58), ("shutdown", True, 51)],
)
@example(photos=1, steps=[("status", False, 0), ("quota_error", False, 0), ("shutdown", False, 35)])
@settings(max_examples=100, deadline=None)
async def test_two_servers_never_lose_or_repeat_an_item(photos, steps):
    """Polls, reviews, cancels, shutdowns, failing copies and refusals for lack of
    capacity on two servers, each after an arbitrary number of loop turns."""
    with pytest.MonkeyPatch.context() as patch:

        async def inline(fn, *args, **kwargs):
            await asyncio.sleep(0)
            return fn(*args, **kwargs)

        patch.setattr(asyncio, "to_thread", inline)
        patch.setattr(pipeline_mod, "run_image_op", inline)
        world = SocialWorld(patch, photos=photos, items_per_photo=2)
        patch.setattr(SocialImportPipelineService, "CAPACITY_RETRY_DELAYS_SECONDS", (0,))
        patch.setattr(SocialImportPipelineService, "_background_tasks", set())
        # An 11 minute timer for approvals that died; none does here.
        patch.setattr(SocialImportPipelineService, "_clean_up_after_dead_approval", _noop_async)
        servers = (world.service(), OtherServer(user_id="user-1", db=world.db))
        to_fail = Counter()

        def failing(kind, error, real):
            async def call(**kwargs):
                if to_fail[kind]:
                    to_fail[kind] -= 1
                    raise error
                return await real(**kwargs)

            return call

        generator = await pipeline_mod.get_image_generation_agent()
        generator.generate_product_image = failing(
            "quota_error", capacity_error(), generator.generate_product_image
        )
        copy = failing(
            "storage_error",
            StorageServiceError("503 slow down"),
            StorageService.copy_temp_image_to_item,
        )
        patch.setattr(StorageService, "copy_temp_image_to_item", staticmethod(copy))

        async def act(kind, service):
            review = next((p for p in world.rows("photos") if p["status"] == _REVIEW), None)
            if kind == "status":
                await service.get_status("job-1")
            elif kind == "cancel":
                await service.cancel_job("job-1")
            elif kind in ("storage_error", "quota_error"):
                to_fail[kind] += 1
            elif kind == "shutdown":
                run = service._tasks.pop("job-1", None)
                if run is not None:
                    run.cancel()
                    await asyncio.wait({run})
            elif review is not None:
                act_on = service.approve_photo if kind == "approve" else service.reject_photo
                try:
                    await act_on("job-1", review["id"])
                except (SocialImportPhotoStateError, ServiceError):
                    pass

        async def settle(pending=()):
            await asyncio.gather(*pending)
            background = SocialImportPipelineService._background_tasks
            while tasks := {t for s in servers for t in s._tasks.values()} | background:
                await asyncio.wait(tasks)

        try:
            pending = []
            for kind, second, turns in steps:
                for _ in range(turns):
                    await asyncio.sleep(0)
                pending.append(asyncio.create_task(act(kind, servers[second])))
            await in_time(settle(pending))

            # Whatever happened, polling and approving bring the import to its end.
            to_fail.clear()
            for _ in range(2 * photos + 1):
                if "capacity_retry_attempts" in world.job["metadata"]:
                    _age(world)  # a shutdown lost the timer of the retry
                await act("status", servers[0])
                await in_time(settle())
                await act("approve", servers[0])
                await in_time(settle())
        finally:
            for service in servers:
                await service.cancel_scheduled_job("job-1")

        refusals = sum(kind == "quota_error" for kind, *_ in steps)
        given_up = refusals > SocialImportPipelineService.CAPACITY_RETRY_MAX_ATTEMPTS
        assert world.job["status"] in ("completed", "cancelled", *["failed"] * given_up)
        rows = world.rows("items")
        per_photo = {p["id"]: [i for i in rows if i["photo_id"] == p["id"]] for p in world.rows("photos")}
        for photo in world.rows("photos"):
            made = len(per_photo[photo["id"]])
            # An import may end while a photo waits for provider capacity.
            assert made in (0, 2) or (made == 1 and photo["status"] in (_QUEUED, _ACTIVE))
        wardrobe = world.db._rows_for("items")
        assert sorted(i["id"] for i in wardrobe) == sorted(
            i["id"] for i in rows if i["status"] == "saved"
        )
        assert all(i["source_image_storage_path"] in world.sources for i in wardrobe)
        for photo in world.rows("photos"):
            if photo["status"] == "approved":
                assert {i["status"] for i in per_photo[photo["id"]]} == {"saved"}
        assert world.temp == set()
        assert world.quota.get("extraction", 0) == len(world.extracted)
        assert world.quota.get("generation", 0) == len(world.generated)
