"""One contract for both in-memory job engines (batch extraction, photoshoot).

Every test runs against both, because the bugs pinned here were drift between
two copies: a DB failure at the terminal write left a job live forever (holding
one of the two process-wide slots), a completion was announced for a job that
another worker had cancelled, and poll-only recovered jobs used up slots.
"""

import asyncio
import copy
import logging
import threading
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from hypothesis import given, settings, strategies as st

from app.api.v1 import batch_processing, photoshoot
from app.core.exceptions import RateLimitError
from app.models.photoshoot import PhotoshootJobStatus
from app.services.batch_extraction_service import BatchExtractionService
from app.services.batch_job_service import (
    MAX_CONCURRENT_BATCH_JOBS,
    BatchJobService,
    BatchJobStatus,
)
from app.services.photoshoot_job_service import (
    MAX_CONCURRENT_PHOTOSHOOT_JOBS,
    PhotoshootJobService,
)
from app.services.photoshoot_service import PhotoshootStreamingService
from app.utils.datetime_util import utcnow

USER = "11111111-1111-1111-1111-111111111111"


class RowDB:
    """One-table-at-a-time Supabase stand-in that applies filters for real.

    ``fail_writes`` / ``fail_reads`` make the matching call raise, like a lost
    connection. ``lose_response`` commits an update and then raises. ``hold``
    parks the next writes in their worker thread until the event is set.
    The quota RPC does what migration 055 does and adds up ``refunded``.
    """

    def __init__(self):
        self.rows = {}
        self.fail_writes = False
        self.fail_reads = False
        self.lose_response = False
        self.closed = False
        self.closed_calls = 0
        self.hold = None
        self.held = threading.Event()
        self.rpc_calls = []
        self.refunded = 0

    def table(self, _name):
        if self.closed:
            self.closed_calls += 1
            raise RuntimeError("Cannot send a request, as the client has been closed.")
        return _Query(self)

    def rpc(self, name, params=None):
        def execute():
            if self.fail_writes:
                raise ConnectionError("db down")
            self.rpc_calls.append((name, params or {}))
            row = self.rows.get(params["p_job_id"])
            if not row or not row.get("reserved_generations"):
                return SimpleNamespace(data=False)
            generated = [i for i in row["items"] if i["status"] == "generated"]
            self.refunded += max(0, row["reserved_generations"] - len(generated))
            row["reserved_generations"] = 0
            return SimpleNamespace(data=True)

        return SimpleNamespace(execute=execute)


class _Query:
    def __init__(self, db):
        self.db, self.filters, self.op, self.payload = db, {}, "select", None

    def select(self, *_args):
        return self

    def maybe_single(self):
        return self

    def upsert(self, payload, on_conflict=None):
        self.op, self.payload = "upsert", copy.deepcopy(payload)
        return self

    def update(self, payload):
        self.op, self.payload = "update", copy.deepcopy(payload)
        return self

    def eq(self, key, value):
        self.filters[key] = value
        return self

    def execute(self):
        if self.op == "select":
            if self.db.fail_reads:
                raise ConnectionError("db down")
        else:
            if self.db.hold is not None:
                self.db.held.set()
                self.db.hold.wait(5)
            if self.db.fail_writes:
                raise ConnectionError("db down")
        if self.op == "upsert":
            self.db.rows[self.payload["id"]] = self.payload
            return SimpleNamespace(data=[self.payload])
        matches = [
            row
            for row in self.db.rows.values()
            if all(row.get(key) == value for key, value in self.filters.items())
        ]
        if self.op == "select":
            return SimpleNamespace(data=copy.deepcopy(matches[0]) if matches else None)
        for row in matches:
            row.update(self.payload)
        if self.db.lose_response:
            raise ConnectionError("response lost")
        return SimpleNamespace(data=matches)


async def _create_batch(db=None, user=USER):
    return await BatchJobService.create_job(
        user, [{"image_id": "img-1", "image_base64": "c291cmNl"}], db=db
    )


async def _create_photoshoot(db=None, user=USER):
    return await PhotoshootJobService.create_job(user, ["c291cmNl"], "aesthetic", 1, db=db)


ENGINES = [
    pytest.param(
        SimpleNamespace(
            service=BatchJobService,
            create=_create_batch,
            statuses=BatchJobStatus,
            running=BatchJobStatus.EXTRACTING,
            done=BatchJobStatus.COMPLETED,
            cap=MAX_CONCURRENT_BATCH_JOBS,
        ),
        id="batch",
    ),
    pytest.param(
        SimpleNamespace(
            service=PhotoshootJobService,
            create=_create_photoshoot,
            statuses=PhotoshootJobStatus,
            running=PhotoshootJobStatus.PROCESSING,
            done=PhotoshootJobStatus.COMPLETE,
            cap=MAX_CONCURRENT_PHOTOSHOOT_JOBS,
        ),
        id="photoshoot",
    ),
]
TERMINAL = {"completed", "cancelled", "failed"}


def _clear():
    for service in (BatchJobService, PhotoshootJobService):
        service._jobs.clear()
        if service._cleanup_task is not None:
            service._cleanup_task.cancel()
            service._cleanup_task = None


@pytest.fixture(autouse=True)
def _isolated_stores():
    _clear()
    yield
    _clear()


# ---------------------------------------------------------------------------
# Terminal writes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("outage", ["write", "lost_cas_then_read"])
@pytest.mark.parametrize("target", ["failed", "completed", "cancelled"])
async def test_terminal_write_failure_still_ends_the_job_and_is_retried(engine, outage, target):
    db = RowDB()
    job = await engine.create(db)
    await engine.service.update_status(job.job_id, engine.running)
    if outage == "write":
        db.fail_writes = True
    else:
        # Another writer moved the row, so the CAS matches nothing, and the
        # status re-read that would explain it fails as well.
        db.rows[job.job_id]["status"] = engine.running.value
        db.fail_reads = True

    if target == "failed":
        await engine.service.set_error(job.job_id, "boom")
        assert job.error_message == "boom"
    elif target == "completed":
        await engine.service.update_status(job.job_id, engine.done)
    else:
        assert await engine.service.cancel_job(job.job_id, USER) is True
        assert job.is_cancelled()

    assert job.status.value == target
    assert engine.service.count_active_jobs() == 0

    # Not evictable while the durable row still says "running" ...
    job.created_at = utcnow() - timedelta(hours=2)
    await engine.service._cleanup_expired_jobs()
    assert job.job_id in engine.service._jobs
    # ... and written, then evicted, once the database is back.
    db.fail_writes = db.fail_reads = False
    await engine.service._cleanup_expired_jobs()
    assert db.rows[job.job_id]["status"] == target
    assert job.job_id not in engine.service._jobs


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_external_terminal_status_wins_over_a_late_local_one(engine):
    db = RowDB()
    job = await engine.create(db)
    db.rows[job.job_id]["status"] = "cancelled"

    assert await engine.service.update_status(job.job_id, engine.done) is False
    assert await engine.service.set_error(job.job_id, "late") is False

    assert job.status == engine.statuses.CANCELLED
    assert job.is_cancelled()
    assert db.rows[job.job_id]["status"] == "cancelled"


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_a_live_job_is_never_evicted(engine):
    job = await engine.create()
    job.created_at = utcnow() - timedelta(hours=5)
    await engine.service._cleanup_expired_jobs()
    assert job.job_id in engine.service._jobs


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_exhaustive_transition_table(engine):
    """Every (from, to) pair: a terminal status is final, nothing else is."""
    for before in engine.statuses:
        for after in engine.statuses:
            _clear()
            db = RowDB()
            job = await engine.create(db)
            job.status = job._persisted_status = before
            db.rows[job.job_id]["status"] = before.value

            changed = await engine.service.update_status(job.job_id, after)

            allowed = before.value not in TERMINAL
            assert changed is allowed, (before, after)
            assert job.status == (after if allowed else before), (before, after)
            if after.value in TERMINAL and allowed:
                assert db.rows[job.job_id]["status"] == after.value
            _clear()


_OPS = st.lists(
    st.sampled_from(
        [
            "run", "complete", "fail", "cancel", "external_cancel",
            "db_down", "reads_down", "lose_response", "db_up", "cleanup",
        ]
    ),
    max_size=14,
)


@pytest.mark.parametrize("engine", ENGINES)
@given(ops=_OPS)
@settings(max_examples=60, deadline=None)
def test_any_sequence_keeps_terminal_final_and_row_converges(engine, ops):
    """Whatever fails in between: a terminal job never becomes live again, a
    terminal job holds no slot, an announced end never changes, and the row is
    terminal once the DB is back."""

    async def scenario():
        _clear()
        service = engine.service
        db = RowDB()
        job = await engine.create(db)
        ended = None
        for op in ops:
            if op == "run":
                await service.update_status(job.job_id, engine.running)
            elif op == "complete":
                await service.update_status(job.job_id, engine.done)
                assert job.status.value in TERMINAL
            elif op == "fail":
                await service.set_error(job.job_id, "boom")
                assert job.status.value in TERMINAL
            elif op == "cancel":
                await service.cancel_job(job.job_id, USER)
                assert job.status.value in TERMINAL
            elif op == "external_cancel":
                if db.rows[job.job_id]["status"] not in TERMINAL:
                    db.rows[job.job_id]["status"] = "cancelled"
            elif op == "db_down":
                db.fail_writes = True
            elif op == "reads_down":
                db.fail_reads = True
            elif op == "lose_response":
                db.lose_response = True
            elif op == "db_up":
                db.fail_writes = db.fail_reads = db.lose_response = False
            else:
                await service._cleanup_expired_jobs()
            terminal = job.status.value in TERMINAL
            assert ended in (None, job.status)
            ended = job.status if terminal else None
            assert service.count_active_jobs() == (0 if terminal else 1)

        db.fail_writes = db.fail_reads = db.lose_response = False
        await service.set_error(job.job_id, "end")
        await service._cleanup_expired_jobs()
        assert job.status.value in TERMINAL
        # They differ only when the job ended here while another worker ended it
        # differently in the row; neither takes back what it announced.
        assert db.rows[job.job_id]["status"] in {job.status.value, "cancelled"}
        if "external_cancel" not in ops:
            assert db.rows[job.job_id]["status"] == job.status.value
        assert not job.persistence_dirty
        _clear()

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# Status polls of a job this process does not run
# ---------------------------------------------------------------------------


async def _poll(engine, job_id, db):
    if engine.service is BatchJobService:
        result = await batch_processing.get_batch_job_status(job_id, user_id=USER, db=db)
        return result.status, result.error
    result = await photoshoot.get_photoshoot_job_status(job_id, user={"id": USER}, db=db)
    return result["data"]["status"], result["data"]["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_a_poll_reports_an_interrupted_job_as_failed(engine):
    """Like the event stream does; "processing" kept poll-only clients waiting.
    The row is left alone, because another worker may be running the job."""
    db = RowDB()
    job = await engine.create(db)
    engine.service._jobs.clear()  # process restart
    before = copy.deepcopy(db.rows)

    for _ in range(2):
        status, error = await _poll(engine, job.job_id, db)
        assert status == "failed"
        assert "cannot resume" in error
    await engine.service._cleanup_expired_jobs()
    assert db.rows == before


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("end", ["completed", "cancelled"])
async def test_a_poll_sees_that_another_worker_ended_the_job(engine, end):
    db = RowDB()
    job = await engine.create(db)
    engine.service._jobs.clear()
    assert (await _poll(engine, job.job_id, db))[0] == "failed"

    db.rows[job.job_id]["status"] = end
    assert await _poll(engine, job.job_id, db) == (end, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_a_poll_during_a_cancel_does_not_lose_the_cancel(engine):
    """The poll reads the row again; it must not replace the job whose failed
    cancel write the cleanup tick still has to repeat."""
    db = RowDB()
    job = await engine.create(db)
    engine.service._jobs.clear()
    db.hold = threading.Event()
    cancel = asyncio.create_task(engine.service.cancel_job(job.job_id, USER, db=db))
    await asyncio.to_thread(db.held.wait, 5)

    await _poll(engine, job.job_id, db)
    db.fail_writes = True
    db.hold.set()
    assert await cancel is True

    db.fail_writes, db.hold = False, None
    await engine.service._cleanup_expired_jobs()
    assert db.rows[job.job_id]["status"] == "cancelled"


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_a_poll_of_a_job_running_here_is_not_failed(engine):
    db = RowDB()
    job = await engine.create(db)
    assert await _poll(engine, job.job_id, db) == ("pending", None)


# ---------------------------------------------------------------------------
# Capacity
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_recovered_jobs_do_not_use_concurrency_slots(engine):
    db = RowDB()
    ids = [(await engine.create(db)).job_id for _ in range(engine.cap)]
    engine.service._jobs.clear()  # process restart
    for job_id in ids:
        shell = await engine.service.get_job(job_id, USER, db=db)
        assert shell.recovered_from_persistence

    assert engine.service.count_active_jobs() == 0
    assert (await engine.create(db)).status.value == "pending"


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_full_server_is_not_reported_as_the_users_own_limit(engine):
    for _ in range(engine.cap):
        await engine.create()
    with pytest.raises(RateLimitError) as exc_info:
        await engine.create()
    assert exc_info.value.error_code == "SERVER_BUSY"
    assert len(engine.service._jobs) == engine.cap


# ---------------------------------------------------------------------------
# Pipelines
# ---------------------------------------------------------------------------


async def _run(engine, db, *, generated, before_finish):
    """Run the real pipeline with the provider work replaced."""
    job = await engine.create(db)
    queue = asyncio.Queue()
    job.subscribers.append(queue)

    async def work(*_args, **_kwargs):
        if generated and engine.service is PhotoshootJobService:
            await PhotoshootJobService.add_generated_image(job.job_id, "i", 0, image_url="https://x/1")
        before_finish(job)

    if engine.service is BatchJobService:
        job.auto_generate = False
        pipeline = BatchExtractionService(USER, db)
        if not generated:
            real_work = work

            async def work(*args, **kwargs):
                await real_work()
                raise RuntimeError("provider exploded")

        with patch.object(pipeline, "_run_extraction_phase", work):
            await pipeline.run_pipeline(job)
    else:
        pipeline = PhotoshootStreamingService(USER, db, is_demo=True)
        with (
            patch.object(pipeline, "_generate_images_streaming", work),
            patch(
                "app.services.photoshoot_service.PhotoshootService.generate_prompts",
                AsyncMock(return_value=[]),
            ),
        ):
            await pipeline.run_pipeline(job)
    events = []
    while not queue.empty():
        events.append(queue.get_nowait()[0]["type"])
    return job, events


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("generated", [True, False], ids=["completes", "fails"])
async def test_pipeline_ends_with_one_matching_event_when_the_db_is_down(engine, generated):
    db = RowDB()
    job, events = await _run(
        engine, db, generated=generated, before_finish=lambda _job: setattr(db, "fail_writes", True)
    )
    assert job.status.value == ("completed" if generated else "failed")
    terminal = [event for event in events if event in {"job_complete", "job_failed"}]
    assert terminal == ["job_complete" if generated else "job_failed"]
    assert engine.service.count_active_jobs() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("generated", [True, False], ids=["completes", "fails"])
async def test_pipeline_does_not_announce_an_end_the_job_did_not_have(engine, generated):
    db = RowDB()

    def cancelled_elsewhere(job):
        db.rows[job.job_id]["status"] = "cancelled"

    job, events = await _run(engine, db, generated=generated, before_finish=cancelled_elsewhere)
    assert job.status.value == "cancelled"
    assert not {"job_complete", "job_failed"} & set(events)


@pytest.mark.asyncio
async def test_unused_quota_is_released_only_once_the_row_shows_what_was_generated():
    """The release RPC counts generated items in the durable row, so releasing
    while that row is stale would refund images the user did receive."""
    db = RowDB()
    job = await _create_batch(db)
    job.reserved_generations = 3
    await BatchJobService.add_detected_items(job.job_id, "img-1", [{"temp_id": "t1"}])
    await BatchJobService.update_item_generation(job.job_id, "t1", generated_image_url="https://x/1")
    db.fail_writes = True
    await BatchJobService.set_error(job.job_id, "boom")
    db.rpc_calls.clear()

    class RpcOnly(RowDB):
        """The RPC works while the row write still fails."""

    release_db = RpcOnly()
    await BatchJobService.release_unused_generation_quota(job, db=release_db)
    assert release_db.rpc_calls == []
    assert job.reserved_generations == 3

    db.fail_writes = False
    job.created_at = utcnow() - timedelta(hours=1)
    await BatchJobService._cleanup_expired_jobs()
    assert db.rows[job.job_id]["items"][0]["generated_image_url"] == "https://x/1"
    assert [name for name, _ in db.rpc_calls] == ["release_job_generation_quota"]
    assert job.reserved_generations == 0


# ---------------------------------------------------------------------------
# Overlapping and impossible writes
# ---------------------------------------------------------------------------


async def _held(db):
    """Wait until a write is parked in the database."""
    assert await asyncio.to_thread(db.held.wait, 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_a_job_outlives_the_client_it_was_created_with(engine, monkeypatch):
    """A gateway blip replaces the shared client and closes the old one while
    the job is running."""
    from app.db.connection import SupabaseDB

    old, new = RowDB(), RowDB()
    job = await engine.create(old)
    new.rows = old.rows
    old.closed = True
    monkeypatch.setattr(SupabaseDB, "_service_instance", new)

    assert await engine.service.update_status(job.job_id, engine.done)
    assert new.rows[job.job_id]["status"] == "completed"
    job.created_at = utcnow() - timedelta(hours=1)
    await engine.service._cleanup_expired_jobs()
    assert job.job_id not in engine.service._jobs
    assert old.closed_calls == 1  # the job switched to the working client


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_a_slow_terminal_write_does_not_block_other_jobs(engine):
    db = RowDB()
    slow, other = await engine.create(db), await engine.create()
    db.hold = threading.Event()
    ending = asyncio.create_task(engine.service.update_status(slow.job_id, engine.done))
    try:
        await _held(db)
        async with asyncio.timeout(1):
            await engine.service.broadcast_event(other.job_id, "progress", {})
            assert await engine.service.update_status(other.job_id, engine.done)
    finally:
        db.hold.set()
    assert await ending


async def _batch_with_one_generated(db, reserved=3):
    job = await BatchJobService.create_job(
        USER, [{"image_id": "img-1", "image_base64": "c291cmNl"}], db=db, reserved_generations=reserved
    )
    await BatchJobService.add_detected_items(job.job_id, "img-1", [{"temp_id": "t1"}])
    await BatchJobService.update_item_generation(job.job_id, "t1", generated_image_url="https://x/1")
    return job


@pytest.mark.asyncio
@pytest.mark.parametrize("held_write", ["tick", "cancel"])
async def test_overlapping_writes_never_refund_a_delivered_image(held_write):
    """While a write is in flight the row does not show the generated image yet.
    A release in that window refunded it, and the late write then put the
    reservation back, ready to be released a second time."""
    db = RowDB()
    job = await _batch_with_one_generated(db)
    db.hold = threading.Event()
    if held_write == "tick":
        first = asyncio.create_task(BatchJobService._cleanup_expired_jobs())
    else:
        first = asyncio.create_task(BatchJobService.cancel_job(job.job_id, USER))
    await _held(db)
    others = [
        asyncio.create_task(BatchJobService.cancel_job(job.job_id, USER)),
        asyncio.create_task(BatchJobService.release_unused_generation_quota(job, db=db)),
    ]
    await asyncio.sleep(0.05)
    assert db.refunded == 0
    db.hold.set()
    await asyncio.gather(first, *others)
    await BatchJobService._cleanup_expired_jobs()

    assert db.rows[job.job_id]["status"] == "cancelled"
    assert db.refunded == 2
    assert db.rows[job.job_id]["reserved_generations"] == 0


@pytest.mark.asyncio
async def test_progress_writes_never_restore_a_released_reservation():
    db = RowDB()
    job = await _batch_with_one_generated(db)
    db.rows[job.job_id]["reserved_generations"] = 0  # released by another worker
    await BatchJobService._cleanup_expired_jobs()
    assert db.rows[job.job_id]["items"][0]["status"] == "generated"
    assert db.rows[job.job_id]["reserved_generations"] == 0


@pytest.mark.asyncio
async def test_a_finished_young_job_is_settled_on_the_next_tick():
    db = RowDB()
    job = await _batch_with_one_generated(db)
    db.fail_writes = True
    await BatchJobService.cancel_job(job.job_id, USER)
    assert db.refunded == 0
    db.fail_writes = False
    await BatchJobService._cleanup_expired_jobs()
    assert db.refunded == 2
    assert job.job_id in BatchJobService._jobs


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_a_row_that_can_never_be_written_does_not_pin_the_job(engine, caplog):
    db = RowDB()
    job = await engine.create(db)
    db.fail_writes = True
    await engine.service.update_status(job.job_id, engine.done)
    job.created_at = utcnow() - timedelta(hours=5)
    await engine.service._cleanup_expired_jobs()
    assert job.job_id in engine.service._jobs

    job.created_at = utcnow() - timedelta(hours=7)
    with caplog.at_level(logging.ERROR):
        await engine.service._cleanup_expired_jobs()
    assert job.job_id not in engine.service._jobs
    assert any("Giving up" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_an_announced_end_stays_and_its_progress_still_reaches_the_row():
    """The job completed here while the database was down, and another worker
    cancelled the row before the retry."""
    db = RowDB()
    job = await _batch_with_one_generated(db)
    db.fail_writes = True
    await BatchJobService.update_status(job.job_id, BatchJobStatus.COMPLETED)
    db.fail_writes = False
    db.rows[job.job_id]["status"] = "cancelled"

    await BatchJobService._cleanup_expired_jobs()

    assert job.status == BatchJobStatus.COMPLETED
    row = db.rows[job.job_id]
    assert (row["status"], row["items"][0]["status"]) == ("cancelled", "generated")
    assert db.refunded == 2


@pytest.mark.asyncio
async def test_cancel_on_a_recovered_shell_keeps_the_owners_newer_progress(monkeypatch):
    """The owner writes its progress after the cancel has read the row."""
    db = RowDB()
    job = await _batch_with_one_generated(db)
    BatchJobService._jobs.clear()
    shell = await BatchJobService.get_job(job.job_id, USER, db=db)
    store = BatchJobService._store
    real_update = store._cas_update

    async def owner_writes_first(*args):
        db.rows[job.job_id]["items"] = [{"temp_id": "t1", "status": "generated"}]
        return await real_update(*args)

    monkeypatch.setattr(store, "_cas_update", owner_writes_first)
    assert await BatchJobService.cancel_job(shell.job_id, USER, db=db)

    row = db.rows[job.job_id]
    assert (row["status"], row["items"][0]["status"]) == ("cancelled", "generated")
    assert db.refunded == 2


@pytest.mark.asyncio
async def test_cancelled_photoshoot_frees_its_payloads():
    def cancel(job):
        job.event_history.append({"type": "image_complete", "data": {}, "id": 1})
        job.cancelled = True

    job, _events = await _run(ENGINES[1].values[0], RowDB(), generated=True, before_finish=cancel)
    assert job.photos == []
    assert job.event_history == []


# ---------------------------------------------------------------------------
# A job whose server is gone
# ---------------------------------------------------------------------------


async def _interrupted(engine, db, *, created_minutes, written_minutes):
    """A shell of a running job, read from a row last written some time ago."""
    job = await engine.create(db)
    engine.service._jobs.clear()
    row = db.rows[job.job_id]
    row.update(
        status=engine.running.value,
        created_at=(utcnow() - timedelta(minutes=created_minutes)).isoformat(),
        updated_at=(utcnow() - timedelta(minutes=written_minutes)).isoformat(),
    )
    if engine.service is BatchJobService:
        row.update(
            reserved_generations=3,
            items=[{"temp_id": "t1", "status": "generated"}, {"temp_id": "t2", "status": "detected"}],
        )
    shell = await engine.service.get_job(job.job_id, USER, db=db)
    assert shell.recovered_from_persistence
    return shell


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_an_abandoned_job_ends_failed_and_is_settled(engine):
    db = RowDB()
    shell = await _interrupted(engine, db, created_minutes=40, written_minutes=31)
    await engine.service._cleanup_expired_jobs()
    row = db.rows[shell.job_id]
    assert row["status"] == "failed"
    assert row["error_message"] == engine.service.interrupted_message
    assert engine.service._jobs == {}
    if engine.service is BatchJobService:
        assert [name for name, _ in db.rpc_calls] == ["release_job_generation_quota"]
        assert (db.refunded, row["reserved_generations"]) == (2, 0)
        assert [item["status"] for item in row["items"]] == ["generated", "detected"]
    await engine.service._cleanup_expired_jobs()
    assert db.refunded in (0, 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("created, written", [(40, 29), (400, 1), (29, 29)])
async def test_a_job_live_on_another_worker_is_not_ended(engine, created, written):
    db = RowDB()
    shell = await _interrupted(engine, db, created_minutes=created, written_minutes=written)
    await engine.service._cleanup_expired_jobs()
    assert db.rows[shell.job_id]["status"] == engine.running.value
    assert db.rpc_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["fail_reads", "fail_writes"])
async def test_an_abandoned_batch_is_refunded_once_the_database_is_back(failure):
    engine = ENGINES[0].values[0]
    db = RowDB()
    shell = await _interrupted(engine, db, created_minutes=40, written_minutes=31)
    setattr(db, failure, True)
    await BatchJobService._cleanup_expired_jobs()
    assert db.refunded == 0 and shell.job_id in BatchJobService._jobs
    setattr(db, failure, False)
    await BatchJobService._cleanup_expired_jobs()
    assert db.refunded == 2 and BatchJobService._jobs == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_an_abandoned_job_that_another_worker_ended_keeps_that_end(engine):
    db = RowDB()
    shell = await _interrupted(engine, db, created_minutes=40, written_minutes=31)
    db.rows[shell.job_id]["status"] = "cancelled"
    await engine.service._cleanup_expired_jobs()
    assert db.rows[shell.job_id]["status"] == "cancelled"
    assert engine.service._jobs == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ENGINES)
async def test_an_abandoned_job_without_a_row_is_dropped(engine):
    db = RowDB()
    await _interrupted(engine, db, created_minutes=40, written_minutes=31)
    db.rows.clear()
    await engine.service._cleanup_expired_jobs()
    assert engine.service._jobs == {}
