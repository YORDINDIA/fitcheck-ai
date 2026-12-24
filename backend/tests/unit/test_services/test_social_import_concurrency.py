"""Reviews, sign-in and cancel while an import run is in flight.

Drives the real pipeline, job store and event service over an in-memory
database; only the providers, storage and quota are fakes.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.exceptions import SocialImportPhotoStateError
from app.models.social_import import SocialImportJobStatus, SocialImportPhotoStatus
from app.services.social_auth_service import SocialAuthService
from app.services.social_import_job_store import TERMINAL_JOB_STATUSES
from app.services.social_import_pipeline_service import SocialImportPipelineService
from app.services.social_scraper_service import SocialScraperService

from tests.utils.social_import_helpers import SocialWorld, make_discovery_result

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
    assert "job-1" not in SocialImportPipelineService._tasks
    assert world.generated and len(world.generated) == 1  # photo 1 only
    assert world.temp == set()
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
    """The run has decided there is nothing to do but has not finished. An
    approval then frees a slot; the queued photo must still be processed."""
    service = world.service()
    real_run = SocialImportPipelineService._run_once
    runs = []

    async def run_then_approve(self, job_id):
        await real_run(self, job_id)
        runs.append(job_id)
        if len(runs) == 1:
            assert world.photo(3)["status"] == "queued"
            await world.service().approve_photo(job_id, "photo-1")

    monkeypatch.setattr(SocialImportPipelineService, "_run_once", run_then_approve)
    await service.schedule_job(service, "job-1")

    await world.until(lambda: world.photo(3)["status"] == "buffered_ready")
    assert world.extracted == [f"https://ig/{n}.jpg" for n in (1, 2, 3)]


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
        "resume": lambda: processing,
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
        assert world.events("job_completed", "job_cancelled", "job_failed") == [
            "job_cancelled" if cancelled else "job_completed"
        ]
        assert world.events()[-1] in ("job_completed", "job_cancelled")
