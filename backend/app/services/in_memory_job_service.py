"""Lifecycle shared by the in-memory job engines (batch extraction, photoshoot).

Admission, the durable row, terminal transitions, event broadcast and eviction
are the same problem for both engines and live here once. Subclasses add their
job type: how to build it, hydrate it from its row, and mutate its progress.

Rules this module owns:

- A terminal status is final, and a job always reaches one in memory even when
  the database is down. The write is then retried by the cleanup tick, and the
  job is not evicted until its row is terminal too, or until it is so old that
  the row is given up on.
- When another worker ended the job first, its status wins and the local one is
  dropped; callers learn that from the return value and must not announce it.
- Only jobs a pipeline in this process is running count against the cap.
- ``_lock`` guards the job store and is never held across a database call. A
  job's own writes are serialized by ``job.persistence_lock``.
"""

import asyncio
from datetime import timedelta
from typing import Any, Dict, List, Optional

from app.core.exceptions import AIServiceError, DatabaseError, RateLimitError
from app.core.logging_config import get_context_logger
from app.services.job_persistence import JobPersistenceStore
from app.utils.datetime_util import parse_utc_datetime, utcnow, utcnow_iso
from app.utils.db import (
    QUOTA_UNAVAILABLE_CLIENT_MESSAGE,
    job_persistence_migration_hint,
    maybe_single_data,
)
from app.utils.process_metrics import log_memory
from app.utils.sse_queue import (
    EVENT_HISTORY_MAX,
    discard_subscriber,
    fanout,
    strip_history_base64,
)

logger = get_context_logger(__name__)

# A job recovered from its row is ended when nobody wrote to the row for the
# active TTL; finished jobs are kept briefly for SSE late-join. Running jobs are
# never dropped.
ACTIVE_JOB_TTL = timedelta(minutes=30)
FINISHED_JOB_TTL = timedelta(minutes=15)
# A finished job whose row still cannot be written is given up on after this.
UNWRITABLE_JOB_TTL = timedelta(hours=6)
CLEANUP_INTERVAL_S = 60

TERMINAL_EVENT_TYPES = frozenset({"job_complete", "job_failed", "job_cancelled"})


class InMemoryJobService:
    """Base for a process-local job store. Never instantiated."""

    # Each subclass owns its own copies of these.
    kind: str  # used in log lines, e.g. "batch"
    max_concurrent: int
    _store: JobPersistenceStore
    _cancelled: Any
    _failed: Any
    interrupted_message: str  # why a job with is_interrupted() ended
    _jobs: Dict[str, Any]
    _lock: asyncio.Lock
    _cleanup_task: Optional[asyncio.Task]

    # ------------------------------------------------------------------
    # Subclass hooks (called with _lock held, except _settle)
    # ------------------------------------------------------------------

    @classmethod
    def _hydrate(cls, row: Dict[str, Any], db: Any) -> Any:
        raise NotImplementedError

    @classmethod
    def _drop_inputs(cls, job: Any) -> None:
        """Free the source photos."""
        raise NotImplementedError

    @classmethod
    def _drop_outputs(cls, job: Any, *, durable_only: bool) -> None:
        """Free generated base64; ``durable_only`` keeps images without a URL."""
        raise NotImplementedError

    @classmethod
    async def _settle(cls, job: Any) -> bool:
        """Reconcile external state of a job that is over; True when done.

        Repeated on every cleanup tick until then. Must not raise.
        """
        return True

    # ------------------------------------------------------------------
    # Admission
    # ------------------------------------------------------------------

    @classmethod
    def is_terminal(cls, job: Any) -> bool:
        return job.status in cls._store.terminal_statuses

    @classmethod
    def is_interrupted(cls, job: Any) -> bool:
        """Whether the job was read from its row and nothing here works on it.

        It is over as far as this process can tell, so clients are told it
        failed. The row is not touched: another worker may be running the job.
        """
        return job.recovered_from_persistence and not cls.is_terminal(job)

    @classmethod
    def count_active_jobs(cls) -> int:
        """Jobs a pipeline in this process is running.

        A job recovered from its row is a poll-only shell nothing here works
        on; counting it let two clients polling after a restart block everyone.
        """
        return sum(
            1
            for job in cls._jobs.values()
            if not job.recovered_from_persistence and not cls.is_terminal(job)
        )

    @classmethod
    def _require_capacity(cls) -> None:
        if cls.count_active_jobs() >= cls.max_concurrent:
            raise RateLimitError(
                message=(
                    "We're processing a lot of requests right now. "
                    "Please try again in a minute."
                ),
                retry_after=60,
                # Server capacity, not the user's own plan limit: clients treat
                # RATE_LIMIT_EXCEEDED as deterministic (no retry, upgrade
                # prompt), which is wrong here (observed 2026-08-03).
                error_code="SERVER_BUSY",
            )

    @classmethod
    async def _admit(cls, job: Any, **log_fields: Any) -> None:
        """Take a slot for ``job`` and write its first row, or raise.

        The row is written only after admission, so a job that loses the race
        for a slot never leaves an orphaned one. If the write fails the slot is
        given back and the caller releases what it reserved.
        """
        async with cls._lock:
            cls._require_capacity()
            cls._jobs[job.job_id] = job

        # A raw postgrest APIError (missing table/columns, stale CHECK) must
        # not surface as an opaque 500: log the actionable hint (in the message
        # text, Railway's drain drops structured fields) and raise the friendly
        # retryable 503, matching the quota-RPC error policy.
        try:
            if not await cls._store.create(job):
                raise DatabaseError(f"Failed to persist {cls.kind} job")
        except Exception as exc:
            async with cls._lock:
                cls._jobs.pop(job.job_id, None)
            if isinstance(exc, AIServiceError):
                raise
            hint = job_persistence_migration_hint(cls._store.table, exc)
            detail = hint or f"Failed to persist {cls.kind} job: {exc}"
            logger.error(
                f"{type(exc).__name__}: {detail}",
                job_id=job.job_id,
                user_id=job.user_id,
                error=str(exc),
            )
            raise AIServiceError(QUOTA_UNAVAILABLE_CLIENT_MESSAGE, retryable=True) from exc

        cls._ensure_cleanup_task()
        log_memory(
            f"{cls.kind}_job_created",
            force=True,
            extra={
                "job_id": job.job_id,
                f"active_{cls.kind}_jobs": cls.count_active_jobs(),
                f"total_{cls.kind}_jobs": len(cls._jobs),
                **log_fields,
            },
        )

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    @classmethod
    async def get_job(cls, job_id: str, user_id: str, db: Any = None) -> Any:
        """Get a job by ID, validating user ownership.

        Jobs this process runs are authoritative in memory. Others are read
        from the row each time until they have ended, because the worker that
        runs them may end them. Reads never trigger a row write.
        """
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and job.user_id == user_id and (db is None or not cls.is_interrupted(job)):
                if db is not None:
                    job.persistence_db = db
                return job
        if db is None:
            return None
        result = await asyncio.to_thread(
            db.table(cls._store.table)
            .select("*")
            .eq("id", job_id)
            .eq("user_id", user_id)
            .maybe_single()
            .execute
        )
        row = maybe_single_data(result)
        if not row:
            return None
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and job.user_id == user_id and (
                # Locked: it is being cancelled here right now.
                not cls.is_interrupted(job) or job.persistence_lock.locked()
            ):
                job.persistence_db = db
                return job
            job = cls._hydrate(row, db)
            if job:
                cls._jobs[job_id] = job
                cls._ensure_cleanup_task()
            return job

    # ------------------------------------------------------------------
    # Status transitions
    # ------------------------------------------------------------------

    @classmethod
    async def _finish(cls, job: Any, status: Any, error: Optional[str] = None) -> bool:
        """End ``job`` with ``status``. The only terminal write.

        Returns whether the job ended with this status. False means it had
        already ended, here or in the durable row. A database failure is not
        False: the job ends in memory and stays dirty, so the cleanup tick
        repeats the write.
        """
        async with job.persistence_lock:
            if cls.is_terminal(job):
                return False
            try:
                written = await cls._store.transition(job, status=status, error_message=error)
            except Exception as exc:
                logger.warning(
                    "Could not persist a terminal job status; will retry",
                    job_id=job.job_id,
                    status=status.value,
                    error_type=type(exc).__name__,
                )
                written = False
            if cls.is_terminal(job) and job.status != status:
                return False
            if not written:
                cls._store.mark_dirty(job)
            job.status = status
            if error is not None:
                job.error_message = error
            if status == cls._cancelled:
                job.cancelled = True
                job.cancel_event.set()
            return True

    @classmethod
    async def update_status(cls, job_id: str, status: Any) -> bool:
        """Set the status; terminal ones are final. Returns whether it applied.

        Terminal transitions are written before returning; progress is coalesced
        into the next flush.
        """
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if not job or cls.is_terminal(job):
                return False
            if status not in cls._store.terminal_statuses:
                job.status = status
                cls._store.mark_dirty(job)
                return True
        return await cls._finish(job, status)

    @classmethod
    async def set_error(cls, job_id: str, error: str) -> bool:
        """End the job as failed. Returns False if it had already ended."""
        async with cls._lock:
            job = cls._jobs.get(job_id)
        return bool(job) and await cls._finish(job, cls._failed, error)

    @classmethod
    async def fail_job(cls, job_id: str, error: str, **details: Any) -> None:
        """The failure path of every pipeline: record, announce, free memory."""
        if await cls.set_error(job_id, error):
            await cls.broadcast_event(job_id, "job_failed", {
                "job_id": job_id,
                "error": error,
                **details,
                "timestamp": utcnow_iso(),
            })
        await cls.release_payloads(job_id)

    @classmethod
    async def cancel_job(cls, job_id: str, user_id: str, db: Any = None) -> bool:
        """Cancel a running job."""
        job = await cls.get_job(job_id, user_id, db=db)
        if not job or not await cls._finish(job, cls._cancelled):
            return False

        await cls.broadcast_event(job_id, "job_cancelled", {
            "job_id": job_id,
            "timestamp": utcnow_iso(),
        })
        logger.info(f"Cancelled {cls.kind} job", job_id=job_id)
        await cls._settle(job)
        return True

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    @classmethod
    async def broadcast_event(cls, job_id: str, event_type: str, data: Dict[str, Any]) -> None:
        """Send an SSE event to all subscribers and keep it for late joiners.

        Never blocks the pipeline on a slow reader: see app/utils/sse_queue.
        Does not touch the durable row; the mutators that change it do.
        """
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if not job:
                return

            # The events route may observe a terminal status just before the
            # pipeline publishes its terminal event. In that window it reserves
            # the next id for the status payload. Reuse that reservation here
            # so reconnects see one terminal event id, not two completions.
            if event_type in TERMINAL_EVENT_TYPES and job.terminal_event_id is not None:
                event_id = job.terminal_event_id
            else:
                event_id = job.next_event_id
                job.next_event_id += 1
                if event_type in TERMINAL_EVENT_TYPES:
                    job.terminal_event_id = event_id
            event = {"type": event_type, "data": data, "id": event_id}

            # History is length-bounded and drops base64 that also has a URL;
            # live subscribers still get the full event.
            job.event_history.append(strip_history_base64(event))
            if len(job.event_history) > EVENT_HISTORY_MAX:
                del job.event_history[:-EVENT_HISTORY_MAX]
            subscribers = list(job.subscribers)

        dropped = fanout(event, subscribers)
        if dropped:
            async with cls._lock:
                job = cls._jobs.get(job_id)
                if job:
                    job.subscribers[:] = [q for q in job.subscribers if q not in dropped]
            logger.warning(
                "Dropped slow SSE subscriber(s)", job_id=job_id, dropped=len(dropped)
            )

    @classmethod
    async def add_subscriber(
        cls, job_id: str, queue: asyncio.Queue, last_event_id: int = 0
    ) -> Optional[List[Dict[str, Any]]]:
        """Subscribe ``queue`` to live events. None when the job is unknown.

        Returns the past events after ``last_event_id``, for the caller to send
        first. They are not put in the queue: it is bounded in bytes, and
        history can hold large images (those without a URL), so a reconnecting
        client would be dropped as too slow before it read anything.
        """
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if not job:
                return None
            job.subscribers.append(queue)
            return [
                event
                for event in job.event_history
                if event.get("id") is None or int(event["id"]) > last_event_id
            ]

    @classmethod
    def terminal_event_type(cls, status: Any) -> str:
        """The event that announces ``status``."""
        return {cls._failed: "job_failed", cls._cancelled: "job_cancelled"}.get(
            status, "job_complete"
        )

    @classmethod
    async def get_terminal_event_id(cls, job_id: str) -> Optional[int]:
        """The id for a finished job's status when it is sent as an event."""
        return None

    @classmethod
    async def get_job_status(cls, job_id: str) -> Optional[Dict[str, Any]]:
        """The status payload for polls and terminal events."""
        raise NotImplementedError

    @classmethod
    async def poll_status(cls, job: Any) -> Optional[Dict[str, Any]]:
        """:meth:`get_job_status` for the /status routes: an interrupted job is
        reported as failed, as the event stream does."""
        status_data = await cls.get_job_status(job.job_id)
        if status_data and cls.is_interrupted(job):
            status_data.update(status=cls._failed.value, error=cls.interrupted_message)
        return status_data

    @classmethod
    async def remove_subscriber(cls, job_id: str, queue: asyncio.Queue) -> None:
        """Remove an SSE subscriber and free its buffered events."""
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and queue in job.subscribers:
                job.subscribers.remove(queue)
            discard_subscriber(queue)

    # ------------------------------------------------------------------
    # Memory
    # ------------------------------------------------------------------

    @classmethod
    async def release_inputs(cls, job_id: str) -> None:
        """Free the source photos once no provider call needs them."""
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if not job:
                return
            cls._drop_inputs(job)
        log_memory(f"{cls.kind}_inputs_released", force=True, extra={"job_id": job_id})

    @classmethod
    async def release_payloads(cls, job_id: str) -> None:
        """Free what a finished job no longer needs.

        Input photos and the replay history go. Generated base64 goes when the
        image also has a durable URL; without one it is the only copy and stays
        for status polls until the job is evicted.
        """
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if not job:
                return
            cls._drop_inputs(job)
            cls._drop_outputs(job, durable_only=True)
            job.event_history.clear()
        log_memory(f"{cls.kind}_payloads_released", force=True, extra={"job_id": job_id})

    @classmethod
    def _ensure_cleanup_task(cls) -> None:
        """Ensure cleanup task is running."""
        if cls._cleanup_task is None or cls._cleanup_task.done():
            cls._cleanup_task = asyncio.create_task(cls._cleanup_loop())

    @classmethod
    async def _cleanup_loop(cls) -> None:
        """Periodically flush dirty jobs and drop expired ones."""
        while True:
            try:
                await asyncio.sleep(CLEANUP_INTERVAL_S)
                await cls._cleanup_expired_jobs()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Cleanup loop error: {e}")

    @classmethod
    async def _end_if_abandoned(cls, job: Any) -> None:
        """End an interrupted job, so that it is settled and evicted like others.

        Another worker may be running it; that one writes its progress to the
        row, so only a row nobody wrote to for ACTIVE_JOB_TTL is ended here.
        """
        if job.persistence_db is not None:
            try:
                row = await cls._store.read(job, "updated_at") or {}
            except Exception as exc:
                logger.warning(
                    "Could not read an interrupted job; will retry",
                    job_id=job.job_id,
                    error_type=type(exc).__name__,
                )
                return
            last_write = parse_utc_datetime(row.get("updated_at"))
            if last_write and utcnow() - last_write <= ACTIVE_JOB_TTL:
                return
        await cls._finish(job, cls._failed, cls.interrupted_message)

    @classmethod
    async def _cleanup_expired_jobs(cls) -> None:
        """Flush dirty rows, free finished payloads, evict expired jobs.

        A live job is never evicted: its pipeline's terminal write would no-op
        and the row would say "running" forever (A2-03). A finished job is not
        evicted while its row is behind (A2-21) or unsettled, for the same
        reason, until UNWRITABLE_JOB_TTL: a row the database keeps rejecting
        must not pin the job for ever.
        """
        # Snapshot under the lock, write outside it, so a slow round trip never
        # blocks job operations.
        async with cls._lock:
            jobs = list(cls._jobs.values())
        for job in jobs:
            if cls.is_interrupted(job) and utcnow() - job.created_at > ACTIVE_JOB_TTL:
                await cls._end_if_abandoned(job)
        await cls._store.flush_all(jobs)
        settled = set()
        for job in jobs:
            if cls.is_terminal(job) and not job.persistence_dirty and await cls._settle(job):
                settled.add(job.job_id)

        now = utcnow()
        expired: List[str] = []
        async with cls._lock:
            for job in jobs:
                age = now - job.created_at
                if cls.is_terminal(job):
                    cls._drop_inputs(job)
                    job.event_history.clear()
                    if age <= FINISHED_JOB_TTL:
                        continue
                    cls._drop_outputs(job, durable_only=False)
                    if job.job_id in settled and not job.persistence_dirty:
                        expired.append(job.job_id)
                    elif age > UNWRITABLE_JOB_TTL:
                        logger.error(
                            f"Giving up on a finished {cls.kind} job whose row or quota "
                            "could not be written",
                            job_id=job.job_id,
                            status=job.status.value,
                        )
                        expired.append(job.job_id)
                elif age > ACTIVE_JOB_TTL:
                    if job.recovered_from_persistence:
                        if age > UNWRITABLE_JOB_TTL:
                            expired.append(job.job_id)
                    else:
                        logger.warning(
                            f"{cls.kind} job exceeded the active TTL but is not terminal; "
                            "keeping it (the pipeline owns the terminal transition)",
                            job_id=job.job_id,
                            status=job.status.value,
                            age_minutes=round(age.total_seconds() / 60, 1),
                        )
            for job_id in expired:
                cls._jobs.pop(job_id, None)

        if expired:
            log_memory(
                f"{cls.kind}_jobs_cleaned",
                force=True,
                extra={"cleaned": len(expired), "remaining": len(cls._jobs)},
            )
