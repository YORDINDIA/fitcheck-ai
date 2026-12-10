"""A missed hosted Supabase 066 must not turn generated photos into failures."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from postgrest.exceptions import APIError

from app.models.photoshoot import PhotoshootJobStatus
from app.services.photoshoot_job_service import PhotoshootJob, PhotoshootJobService
from app.utils.datetime_util import utcnow


def _constraint_error(constraint="photoshoot_jobs_status_check", code="23514"):
    return APIError({
        "code": code,
        "message": f'new row for relation "photoshoot_jobs" violates check constraint "{constraint}"',
        "details": "private prompt and private asset URL",
        "hint": None,
    })


def _fixture(monkeypatch):
    db = Mock()
    table = db.table.return_value
    update = table.update.return_value
    # Enforce the status compare-and-set predicate for both attempts.
    update.eq.return_value = update
    job = PhotoshootJob(
        job_id="ps-test", user_id="owner", status=PhotoshootJobStatus.PROCESSING,
        created_at=utcnow(), photos=[], use_case="linkedin", persistence_db=db,
    )
    job._persisted_status = PhotoshootJobStatus.PROCESSING
    monkeypatch.setattr(PhotoshootJobService, "_jobs", {job.job_id: job})
    return job, table, update


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.asyncio
async def test_complete_writes_canonical_or_retries_legacy_under_same_cas(
    monkeypatch, caplog, legacy,
):
    job, table, update = _fixture(monkeypatch)
    success = SimpleNamespace(data=[{"id": job.job_id}])
    update.execute.side_effect = [_constraint_error(), success] if legacy else [success]

    await PhotoshootJobService.update_status(job.job_id, PhotoshootJobStatus.COMPLETE)

    assert job.status is PhotoshootJobStatus.COMPLETE
    assert job._persisted_status is PhotoshootJobStatus.COMPLETE
    statuses = [call.args[0]["status"] for call in table.update.call_args_list]
    assert statuses == (["completed", "complete"] if legacy else ["completed"])
    assert [call.args for call in update.eq.call_args_list] == [
        ("id", job.job_id), ("user_id", job.user_id), ("status", "processing"),
    ] * len(statuses)
    assert ("apply migration 066" in caplog.text) is legacy
    assert "private prompt" not in caplog.text


@pytest.mark.parametrize("constraint,code", [
    ("photoshoot_jobs_num_images_check", "23514"),
    ("photoshoot_jobs_status_check", "55000"),
])
@pytest.mark.asyncio
async def test_unrelated_database_error_does_not_retry(monkeypatch, constraint, code):
    job, table, update = _fixture(monkeypatch)
    update.execute.side_effect = _constraint_error(constraint, code)

    with pytest.raises(APIError):
        await PhotoshootJobService.update_status(job.job_id, PhotoshootJobStatus.COMPLETE)

    assert table.update.call_count == 1
    assert job.status is PhotoshootJobStatus.PROCESSING


@pytest.mark.asyncio
async def test_concurrent_legacy_completion_is_adopted_as_terminal(monkeypatch):
    job, table, update = _fixture(monkeypatch)
    update.execute.return_value = SimpleNamespace(data=[])
    select = table.select.return_value
    select.eq.return_value = select
    select.maybe_single.return_value.execute.return_value = SimpleNamespace(
        data={"status": "complete"},
    )

    await PhotoshootJobService.update_status(job.job_id, PhotoshootJobStatus.FAILED)

    assert job.status is PhotoshootJobStatus.COMPLETE
    assert table.update.call_count == 1


def test_legacy_durable_row_hydrates_as_canonical_completed():
    job = PhotoshootJobService._hydrate(
        {"id": "ps-test", "user_id": "owner", "status": "complete"}, Mock(),
    )
    assert job is not None
    assert job.status is PhotoshootJobStatus.COMPLETE
