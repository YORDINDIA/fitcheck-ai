"""
Orchestration for social URL import queue.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import date, timedelta
from functools import partial
import httpx
import uuid
from app.utils.datetime_util import parse_utc_datetime, utc_today, utcnow, utcnow_iso
from typing import Any, Awaitable, Callable, Dict, List, Optional, TypeVar
from weakref import WeakValueDictionary

from app.agents.image_generation_agent import get_image_generation_agent
from app.agents.item_extraction_agent import get_item_extraction_agent
from app.core.concurrency import EXTRACTION_SEMAPHORE
from app.core.config import settings
from app.core.exceptions import (
    ServiceError,
    SocialImportAuthRequiredError,
    SocialImportError,
    SocialImportJobNotFoundError,
    SocialImportPhotoNotFoundError,
    SocialImportPhotoStateError,
)
from app.core.image_executor import run_image_op
from app.core.logging_config import get_context_logger
from app.models.social_import import (
    SocialImportItemStatus,
    SocialImportJobStatus,
    SocialImportPhotoStatus,
    SocialPlatform,
)
from app.models.subscription import OperationType
from app.services.ai_service import AIService
from app.services.ai_settings_service import AISettingsService
from app.services.item_save_service import release_embedding_reservation
from app.services.social_auth_service import SocialAuthService
from app.services.social_import_event_service import SocialImportEventService
from app.services.social_import_job_store import (
    SAVING_SINCE_KEY,
    SAVING_TIMEOUT_SECONDS,
    TERMINAL_JOB_STATUSES,
    SocialImportJobStore,
    is_being_saved,
)
from app.services.social_scraper_service import SocialScraperService
from app.services.storage_service import StorageService
from app.services.vector_service import get_vector_service
from app.utils.image_processing import resolve_product_reference_image
from app.utils.retry import with_retry
from app.utils.tasks import spawn_background_task

logger = get_context_logger(__name__)

T = TypeVar("T")

_REVIEWABLE_PHOTO_STATUSES = (
    SocialImportPhotoStatus.AWAITING_REVIEW,
    SocialImportPhotoStatus.BUFFERED_READY,
)
_UNSAVED_ITEM_STATUSES = (SocialImportItemStatus.GENERATED, SocialImportItemStatus.EDITED)
_BEING_SAVED = "This photo is already being saved. Please try again in a few minutes."
_TERMINAL_JOB_VALUES = {status.value for status in TERMINAL_JOB_STATUSES}


async def _finish_despite_cancel(
    awaitable: Awaitable[T], on_result: Callable[[T], None] = lambda _: None
) -> T:
    """Await a write that keeps running in its worker thread after a cancel.

    On cancellation the write is waited for and handed to ``on_result`` before
    CancelledError continues, so the canceller can clean up what it left.
    """
    write = asyncio.ensure_future(awaitable)
    try:
        result = await asyncio.shield(write)
    except asyncio.CancelledError:
        await asyncio.wait({write})
        if not write.cancelled() and write.exception() is None:
            on_result(write.result())
        raise
    on_result(result)
    return result


class SocialImportPipelineService:
    """Coordinates discovery, processing, and per-photo approval queueing.

    At most one run per job is live in this process (``_tasks``). A run never
    holds the job lock while it calls a provider: the lock covers only the
    steps that read the review slots and then write them, so reviews, sign-in
    and cancel do not wait for the photo being processed.
    """

    _tasks: Dict[str, asyncio.Task] = {}
    # Weak: a lock lives exactly as long as somebody holds it or waits for it.
    _locks: "WeakValueDictionary[str, asyncio.Lock]" = WeakValueDictionary()
    # Strong references to one-shot background tasks (the capacity-exhaustion
    # retry sleep). The event loop only keeps weak references, so a discarded
    # create_task() result can be GC'd mid-sleep and the retry never fires,
    # leaving a capacity-paused job stuck in `processing` with queued photos.
    # Same pattern as batch_processing._pipeline_tasks / photoshoot._pipeline_tasks.
    _background_tasks: "set[asyncio.Task]" = set()

    # Pagination safeguards to prevent infinite loops
    MAX_DISCOVERY_ITERATIONS = 100  # Max pages to fetch per job
    MAX_DISCOVERY_PHOTOS = 2000     # Hard limit on photos per job
    DISCOVERY_RETRY_ATTEMPTS = 3
    DISCOVERY_RETRY_BASE_DELAY_SECONDS = 1.0
    # Automatic re-attempts after upstream AI capacity exhaustion. Capped
    # exponential backoff (A4-01): each retry probes the provider once, and
    # after CAPACITY_RETRY_MAX_ATTEMPTS failures the job is paused (FAILED
    # with a clear, retryable message) instead of grinding through every
    # remaining photo in an unbounded 5-minute loop.
    CAPACITY_RETRY_DELAYS_SECONDS = (60, 120, 240, 480)
    CAPACITY_RETRY_MAX_ATTEMPTS = 5
    # A4-04: a job left in `processing`/`discovering` by a crashed or
    # restarted process never resumes on its own (only PAUSED_RATE_LIMITED
    # auto-resumes today). Any job stuck in those states for longer than this
    # is recovered by the get_status sweep: stuck photos are requeued and the
    # job is re-scheduled from its pre-run state.
    STALE_JOB_THRESHOLD_SECONDS = 600
    # How long a cancel waits for the run to finish the write it is in.
    CANCEL_WAIT_SECONDS = 15
    # A mark that stays blocks reviews of its photo for SAVING_TIMEOUT_SECONDS.
    UNMARK_RETRY_DELAY_SECONDS = 0.2

    def __init__(self, *, user_id: str, db):
        self.user_id = user_id
        self.db = db
        # Set when upstream AI capacity is exhausted (Gemini free-tier quota +
        # Agnes fallback both failed). Stops _run_queue from grinding through
        # every remaining photo. Per-instance == per-job run.
        self._capacity_exhausted = False

    @classmethod
    def _job_lock(cls, job_id: str) -> asyncio.Lock:
        lock = cls._locks.get(job_id)
        if lock is None:
            lock = asyncio.Lock()
            cls._locks[job_id] = lock
        return lock

    @classmethod
    async def schedule_job(
        cls, service: "SocialImportPipelineService", job_id: str
    ) -> None:
        # A live run sees the new state in its next _next_photo. It cannot have
        # had its last one yet: that call holds the job lock, like every caller
        # that changes the state, and the run ends without waiting after it.
        if cls._has_live_run(job_id):
            return
        cls._tasks[job_id] = asyncio.create_task(service.run(job_id))

    @classmethod
    def _has_live_run(cls, job_id: str) -> bool:
        task = cls._tasks.get(job_id)
        return task is not None and not task.done()

    @classmethod
    async def cancel_scheduled_job(cls, job_id: str) -> None:
        """Cancel the job's run and wait until it has stopped writing."""
        task = cls._tasks.pop(job_id, None)
        if task and not task.done():
            task.cancel()
            await asyncio.wait({task}, timeout=cls.CANCEL_WAIT_SECONDS)

    async def _schedule_capacity_retry(self, job_id: str, delay_seconds: float) -> None:
        """Re-run a capacity-exhausted job after ``delay_seconds``.

        Provider 429/5xx capacity is transient; the backoff keeps retry
        intensity bounded while still letting the job resume automatically
        instead of sitting in ``processing`` forever. The attempt budget is
        enforced by ``_handle_capacity_exhaustion`` before this is spawned.
        """
        try:
            await asyncio.sleep(delay_seconds)
        except asyncio.CancelledError:
            return
        await self.schedule_job(self, job_id)

    async def _handle_capacity_exhaustion(self, job_id: str) -> None:
        """Apply the capped-backoff policy after upstream capacity exhaustion.

        - Increments the persistent ``capacity_retry_attempts`` counter in
          the job metadata (survives process restarts and retry runs, which
          create a fresh service instance).
        - Re-schedules the job with the next backoff delay (60/120/240/480s).
        - After CAPACITY_RETRY_MAX_ATTEMPTS failures the job is paused with a
          clear status/error instead of looping forever; photos stay queued so
          a fresh job (or future resume path) can reprocess them.
        """
        job = await SocialImportJobStore.get_job(
            self.db, job_id=job_id, user_id=self.user_id
        )
        if not job:
            return

        metadata = dict(job.get("metadata") or {})
        try:
            attempts = int(metadata.get("capacity_retry_attempts") or 0)
        except (TypeError, ValueError):
            attempts = 0

        if attempts >= self.CAPACITY_RETRY_MAX_ATTEMPTS:
            message = (
                "AI service capacity exhausted after repeated retries; the "
                "import is paused. Please retry the import later."
            )
            await self._fail_job(job_id, message, retryable=True)
            return

        metadata["capacity_retry_attempts"] = attempts + 1
        delays = self.CAPACITY_RETRY_DELAYS_SECONDS or (0,)
        delay = delays[min(attempts, len(delays) - 1)]
        counted = await SocialImportJobStore.update_job(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            updates={"metadata": metadata},
            exclude_statuses=TERMINAL_JOB_STATUSES,
        )
        if counted is None:
            return
        await self._sync_job_counters(job_id)
        await self._publish_event(
            job_id,
            "job_updated",
            {
                "job_id": job_id,
                "status": SocialImportJobStatus.PROCESSING.value,
                "message": "AI service capacity exhausted; retrying in a few minutes",
                "retry_after_seconds": delay,
            },
        )
        # The task is strongly referenced (see _background_tasks) so it cannot
        # be GC'd mid-sleep before the retry fires.
        self._spawn_background(self._schedule_capacity_retry(job_id, delay))

    async def _clear_capacity_retry_state(self, job_id: str) -> None:
        """Reset the capacity retry counter once the pipeline makes real
        progress, so a later capacity outage starts a fresh backoff budget."""
        # Best-effort like the job counters (A4-05): a failure here must not
        # fail the photo/job that just made progress - only the stale counter
        # is lost, and the next exhaustion re-initializes it anyway.
        try:
            job = await SocialImportJobStore.get_job(
                self.db, job_id=job_id, user_id=self.user_id
            )
            if not job:
                return
            metadata = dict(job.get("metadata") or {})
            if "capacity_retry_attempts" not in metadata:
                return
            metadata.pop("capacity_retry_attempts", None)
            await SocialImportJobStore.update_job(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                updates={"metadata": metadata},
            )
        except Exception as reset_err:  # noqa: BLE001 - reset must not fail the photo
            logger.warning(
                "Failed to reset capacity retry state; continuing",
                extra={"job_id": job_id, "error": str(reset_err)[:300]},
            )

    @classmethod
    async def _cleanup_job_resources(cls, job_id: str) -> None:
        """Drop the job's task entry, unless it already belongs to a newer run."""
        task = cls._tasks.get(job_id)
        if task is not None and (task.done() or task is asyncio.current_task()):
            del cls._tasks[job_id]

    @classmethod
    def _spawn_background(cls, coro: "Any") -> asyncio.Task:
        """Kick off a one-shot background task while holding a strong reference."""
        return spawn_background_task(coro, cls._background_tasks)

    async def _publish_event(
        self, job_id: str, event_type: str, payload: Dict[str, Any]
    ) -> None:
        """Publish an event to the social import event stream."""
        await SocialImportEventService.publish(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            event_type=event_type,
            payload=payload,
        )

    async def _fail_job(self, job_id: str, error: str, **details: Any) -> None:
        """Mark the job FAILED and announce it, unless it has already ended."""
        failed = await SocialImportJobStore.set_job_status(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            status=SocialImportJobStatus.FAILED,
            error_message=error,
            exclude_statuses=TERMINAL_JOB_STATUSES,
        )
        if failed is None:
            return
        # Photos already up for review can still be approved.
        await self._clean_up_ended_job(job_id, keep_reviewable=True)
        await self._publish_event(
            job_id, "job_failed", {"job_id": job_id, "error": error, **details}
        )

    async def _clean_up_ended_job(self, job_id: str, *, keep_reviewable: bool = False) -> None:
        """Delete what a finished import must not keep. Never raises; may be repeated."""
        scope = {"job_id": job_id, "user_id": self.user_id}

        async def delete_images() -> None:
            generated, sources = await SocialImportJobStore.list_unsaved_image_paths(
                self.db, **scope, keep_reviewable=keep_reviewable
            )
            await self._delete_images(job_id, generated, sources)

        await self._best_effort(
            "delete stored credentials",
            job_id,
            SocialImportJobStore.delete_job_artifacts(self.db, **scope),
        )
        await self._best_effort("delete unsaved images", job_id, delete_images())

    async def _delete_images(
        self, job_id: str, generated: List[str], sources: List[str]
    ) -> None:
        """Delete generated images, and the source photos no wardrobe item uses."""

        async def delete_sources() -> None:
            free = await StorageService.sources_no_item_uses(self.db, self.user_id, sources)
            await StorageService.cleanup_temp_images(self.db, free)

        await StorageService.cleanup_temp_images(self.db, generated)
        await self._best_effort("delete source photos", job_id, delete_sources())

    async def _best_effort(self, what: str, job_id: str, step: Awaitable[Any]) -> None:
        """Run a cleanup step whose failure must not change the job's outcome."""
        try:
            await step
        except Exception as error:
            logger.warning(
                f"Social import could not {what}",
                job_id=job_id,
                user_id=self.user_id,
                error=str(error)[:300],
            )

    async def run(self, job_id: str) -> None:
        """Drive the job until it finishes or waits for the user."""
        try:
            await self._run(job_id)
        finally:
            # First: a review from here on must start a new run.
            await self._cleanup_job_resources(job_id)
            # A cancel on another instance could not see what this run made since.
            await self._best_effort("clean up", job_id, self._clean_up_if_cancelled(job_id))

    async def _run(self, job_id: str) -> None:
        # Each run is a fresh attempt: a retry scheduled after capacity
        # exhaustion must not inherit the previous run's exhausted flag.
        self._capacity_exhausted = False
        logger.info(
            "Social import job started",
            job_id=job_id,
            user_id=self.user_id,
        )
        # Any user's: the timer that deletes them is lost in a restart, and
        # startup only finds those that had expired by then.
        await self._delete_expired_credentials(job_id)
        job = await SocialImportJobStore.get_job(
            self.db, job_id=job_id, user_id=self.user_id
        )
        if not job:
            logger.warning(
                "Job not found during run",
                job_id=job_id,
                user_id=self.user_id,
            )
            return

        status = job.get("status")
        if status in _TERMINAL_JOB_VALUES:
            logger.debug(
                "Job already in terminal state",
                job_id=job_id,
                status=status,
            )
            return

        try:
            if not job.get("discovery_completed"):
                logger.info(
                    "Starting photo discovery",
                    job_id=job_id,
                    platform=job.get("platform"),
                )
                await self._discover_all_photos(job_id)
                job = await SocialImportJobStore.get_job(
                    self.db, job_id=job_id, user_id=self.user_id
                )
                if not job:
                    logger.warning(
                        "Job disappeared after discovery",
                        job_id=job_id,
                    )
                    return

                if job.get("status") == SocialImportJobStatus.FAILED.value:
                    return

            if job.get("status") == SocialImportJobStatus.AWAITING_AUTH.value:
                logger.info(
                    "Job awaiting authentication",
                    job_id=job_id,
                )
                return

            await self._run_queue(job_id)
        except SocialImportAuthRequiredError:
            logger.info(
                "Authentication required for job",
                job_id=job_id,
            )
            # Job already moved to awaiting_auth and should resume after auth submission.
            return
        except asyncio.CancelledError:
            logger.info(
                "Job cancelled",
                job_id=job_id,
            )
            raise
        except Exception as e:
            logger.exception(
                "Job failed with error",
                job_id=job_id,
                error=str(e),
            )
            await self._fail_job(job_id, str(e))

    async def _discover_all_photos(self, job_id: str) -> None:
        job = await SocialImportJobStore.get_job(
            self.db, job_id=job_id, user_id=self.user_id
        )
        if not job:
            raise SocialImportJobNotFoundError(job_id)

        job_metadata = dict(job.get("metadata") or {})

        discovering = await SocialImportJobStore.set_job_status(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            status=SocialImportJobStatus.DISCOVERING,
            error_message=None,
            exclude_statuses=TERMINAL_JOB_STATUSES,
        )
        if discovering is None:
            # Terminal guard refused the write: skip discovery entirely.
            return
        await self._publish_event(
            job_id,
            "job_updated",
            {
                "job_id": job_id,
                "status": SocialImportJobStatus.DISCOVERING.value,
            },
        )

        stored_cursor = job_metadata.get("discovery_cursor")
        cursor: Optional[str] = stored_cursor if isinstance(stored_cursor, str) and stored_cursor else None
        ordinal = int(job.get("discovered_photos") or 0) + 1
        try:
            iteration_count = int(job_metadata.get("discovery_iteration") or 0)
        except (TypeError, ValueError):
            iteration_count = 0

        while iteration_count < self.MAX_DISCOVERY_ITERATIONS:
            iteration_count += 1
            auth_session = await SocialAuthService.get_active_session(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
            )
            async def _discover() -> Any:
                discovered = await SocialScraperService.discover_profile_photos(
                    normalized_url=job["normalized_url"],
                    platform=SocialPlatform(job["platform"]),
                    auth_session=auth_session,
                    cursor=cursor,
                )
                if discovered is None:
                    raise RuntimeError("Photo discovery returned no result")
                discovery_metadata = discovered.metadata or {}
                if (
                    discovery_metadata.get("error_type")
                    in {"discovery_failure", "fetch_failure"}
                    or discovery_metadata.get("error")
                ):
                    # Transient network/HTTP failures are returned as a result
                    # by the scraper, not raised; surface them as exceptions
                    # so with_retry applies DISCOVERY_RETRY_ATTEMPTS instead
                    # of entering the FAILED path immediately.
                    raise RuntimeError(
                        discovery_metadata.get("message")
                        or discovery_metadata.get("error")
                        or "Photo discovery failed"
                    )
                return discovered

            def _log_discovery_retry(attempt: int, error: Exception, delay: float) -> None:
                logger.warning(
                    "Retrying photo discovery",
                    job_id=job_id,
                    user_id=self.user_id,
                    attempt=attempt,
                    max_attempts=self.DISCOVERY_RETRY_ATTEMPTS,
                    error=str(error),
                    retry_delay_seconds=round(delay, 2),
                )

            try:
                result = await with_retry(
                    _discover,
                    max_retries=self.DISCOVERY_RETRY_ATTEMPTS - 1,
                    initial_delay=self.DISCOVERY_RETRY_BASE_DELAY_SECONDS,
                    backoff_factor=1.5,
                    max_delay=10.0,
                    on_retry=_log_discovery_retry,
                )
            except Exception as discovery_error:
                raise RuntimeError(
                    f"Photo discovery failed after retries: {discovery_error}"
                )

            async with self._job_lock(job_id):
                # Guarded write before any session, photo, or cursor write. A refused
                # write means the job went terminal during the fetch: write nothing.
                live_write = await SocialImportJobStore.update_job(
                    self.db,
                    job_id=job_id,
                    user_id=self.user_id,
                    updates={"status": SocialImportJobStatus.DISCOVERING.value},
                    exclude_statuses=TERMINAL_JOB_STATUSES,
                )
                if live_write is None:
                    # Terminal guard refused the write: persist nothing for this job.
                    return

                if await self._signed_in_again(job_id, auth_session):
                    # Keep the newer credentials, and use them before asking
                    # the user to sign in.
                    if result.requires_auth:
                        continue
                else:
                    await _finish_despite_cancel(
                        self._persist_scraper_session_from_payload(
                            job_id=job_id,
                            auth_session=auth_session,
                        )
                    )

                if result.requires_auth:
                    # Build auth required event with metadata
                    auth_metadata = result.metadata or {}
                    reason = auth_metadata.get("reason", "auth_required")
                    error_message = auth_metadata.get("message")
                    two_factor_identifier = auth_metadata.get("two_factor_identifier")

                    # Persist two-factor challenge state so OTP retries can resume login.
                    session_payload = (auth_session or {}).get("session_payload") or {}
                    if (
                        two_factor_identifier
                        and session_payload.get("username")
                        and session_payload.get("password")
                    ):
                        try:
                            await _finish_despite_cancel(
                                SocialAuthService.store_scraper_session(
                                    self.db,
                                    job_id=job_id,
                                    user_id=self.user_id,
                                    username=session_payload["username"],
                                    password=session_payload["password"],
                                    otp_code=session_payload.get("otp_code"),
                                    two_factor_identifier=two_factor_identifier,
                                    sessionid=session_payload.get("sessionid"),
                                    csrftoken=session_payload.get("csrftoken"),
                                    ds_user_id=session_payload.get("ds_user_id"),
                                )
                            )
                        except Exception as persist_error:
                            logger.warning(
                                "Failed to persist two-factor identifier",
                                job_id=job_id,
                                user_id=self.user_id,
                                error=str(persist_error),
                            )

                    existing_metadata = dict(job_metadata)
                    existing_metadata["discovery_iteration"] = iteration_count
                    if cursor:
                        existing_metadata["discovery_cursor"] = cursor
                    else:
                        existing_metadata.pop("discovery_cursor", None)
                    existing_metadata.update(
                        {
                            "auth_reason": reason,
                            "auth_message": error_message,
                        }
                    )
                    if "two_factor_identifier" in auth_metadata:
                        existing_metadata["two_factor_identifier"] = auth_metadata["two_factor_identifier"]
                    else:
                        existing_metadata.pop("two_factor_identifier", None)
                    if "checkpoint_url" in auth_metadata:
                        existing_metadata["checkpoint_url"] = auth_metadata["checkpoint_url"]
                    else:
                        existing_metadata.pop("checkpoint_url", None)

                    awaiting_update = await SocialImportJobStore.update_job(
                        self.db,
                        job_id=job_id,
                        user_id=self.user_id,
                        updates={
                            "status": SocialImportJobStatus.AWAITING_AUTH.value,
                            "auth_required": True,
                            "error_message": error_message,
                            "metadata": existing_metadata,
                        },
                        exclude_statuses=TERMINAL_JOB_STATUSES,
                    )
                    if awaiting_update is None:
                        # Terminal guard refused the write: no auth_required event.
                        return

                    event_payload = {
                        "job_id": job_id,
                        "status": SocialImportJobStatus.AWAITING_AUTH.value,
                        "reason": reason,
                        "message": error_message or "Login required to continue importing this profile",
                    }

                    # Include additional metadata for specific auth flows
                    if "two_factor_identifier" in auth_metadata:
                        event_payload["two_factor_identifier"] = auth_metadata["two_factor_identifier"]
                    if "checkpoint_url" in auth_metadata:
                        event_payload["checkpoint_url"] = auth_metadata["checkpoint_url"]

                    await self._publish_event(
                        job_id,
                        "auth_required",
                        event_payload,
                    )
                    raise SocialImportAuthRequiredError()

            # Check if adding these photos would exceed the max limit
            current_count = ordinal - 1
            photos_to_add = result.photos
            if current_count + len(photos_to_add) > self.MAX_DISCOVERY_PHOTOS:
                allowed_count = self.MAX_DISCOVERY_PHOTOS - current_count
                photos_to_add = photos_to_add[:allowed_count]

            inserted = await SocialImportJobStore.add_discovered_photos(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                start_ordinal=ordinal,
                photos=[photo.model_dump() for photo in photos_to_add],
            )
            ordinal += len(inserted)

            # If we've hit the max photos limit, stop discovery
            if ordinal > self.MAX_DISCOVERY_PHOTOS:
                break

            if inserted:
                await self._publish_event(
                    job_id,
                    "photo_discovered",
                    {
                        "job_id": job_id,
                        "count": len(inserted),
                        "discovered_photos": ordinal - 1,
                    },
                )

            if result.exhausted:
                break

            cursor = result.next_cursor
            if not cursor:
                break

            job_metadata["discovery_cursor"] = cursor
            job_metadata["discovery_iteration"] = iteration_count
            cursor_write = await SocialImportJobStore.update_job(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                updates={"metadata": job_metadata},
                exclude_statuses=TERMINAL_JOB_STATUSES,
            )
            if cursor_write is None:
                # Terminal guard refused the write: do not persist the cursor.
                return

        job_metadata.pop("discovery_cursor", None)
        job_metadata.pop("discovery_iteration", None)

        completed_update = await SocialImportJobStore.update_job(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            updates={
                "discovery_completed": True,
                "auth_required": False,
                "status": SocialImportJobStatus.PROCESSING.value,
                "metadata": job_metadata,
            },
            exclude_statuses=TERMINAL_JOB_STATUSES,
        )
        if completed_update is None:
            # Terminal guard refused the write: no job_updated event.
            return
        await self._publish_event(
            job_id,
            "job_updated",
            {
                "job_id": job_id,
                "status": SocialImportJobStatus.PROCESSING.value,
                "discovery_completed": True,
            },
        )

    async def _run_queue(self, job_id: str) -> None:
        processing_write = await SocialImportJobStore.set_job_status(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            status=SocialImportJobStatus.PROCESSING,
            error_message=None,
            exclude_statuses=TERMINAL_JOB_STATUSES,
        )
        if processing_write is None:
            # Job went terminal (cancelled, completed, or failed) before the
            # queue started. Stop: no photo is claimed or processed.
            return

        # Keep pumping until we are blocked on user review/auth or completed.
        while True:
            if self._capacity_exhausted:
                # Upstream AI capacity exhausted mid-run; don't claim more
                # photos (each would just fail the same way). Apply the
                # capped-backoff policy: bounded retries, then a clear pause.
                await self._handle_capacity_exhaustion(job_id)
                return
            photo: Optional[Dict[str, Any]] = None

            def claimed(row: Optional[Dict[str, Any]]) -> None:
                nonlocal photo
                photo = row

            try:
                async with self._job_lock(job_id):
                    photo = await self._next_photo(job_id, claimed)
                if photo is None:
                    return
                await self._process_single_photo(job_id, photo)
            except asyncio.CancelledError:
                if photo is not None:
                    await self._best_effort(
                        "requeue the photo", job_id, self._hand_back(job_id, photo["id"])
                    )
                raise

    async def _hand_back(self, job_id: str, photo_id: str) -> None:
        """The server is shutting down: let the next one start with this photo
        instead of waiting until it counts as abandoned."""
        job = await SocialImportJobStore.get_job(
            self.db, job_id=job_id, user_id=self.user_id
        )
        if job and job.get("status") not in _TERMINAL_JOB_VALUES:
            await SocialImportJobStore.update_photo(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                photo_id=photo_id,
                updates={
                    "status": SocialImportPhotoStatus.QUEUED.value,
                    "processing_started_at": None,
                },
                only_statuses=(SocialImportPhotoStatus.PROCESSING,),
            )

    async def _next_photo(
        self, job_id: str, on_claim: Callable[[Optional[Dict[str, Any]]], None]
    ) -> Optional[Dict[str, Any]]:
        """Claim the photo to process next, or settle the job and return None.

        ``on_claim`` gets the claimed row even when a cancel arrives meanwhile.

        One photo waits for review and one is prepared behind it. The caller
        holds the job lock, so a review cannot change the slots in between.
        """
        job = await SocialImportJobStore.get_job(
            self.db, job_id=job_id, user_id=self.user_id
        )
        if not job or job.get("status") in _TERMINAL_JOB_VALUES | {
            SocialImportJobStatus.AWAITING_AUTH.value,
            SocialImportJobStatus.PAUSED_RATE_LIMITED.value,
        }:
            return None

        slots = await SocialImportJobStore.get_slots(
            self.db, job_id=job_id, user_id=self.user_id
        )
        if slots["processing"]:
            # Not claimed by this run. Another instance may be working on it (a
            # deploy overlaps two), or it died; its age tells them apart.
            started_before = utcnow() - timedelta(seconds=self.STALE_JOB_THRESHOLD_SECONDS)
            return await _finish_despite_cancel(
                SocialImportJobStore.take_over_photo(
                    self.db,
                    photo=slots["processing"],
                    user_id=self.user_id,
                    started_before=started_before,
                ),
                on_claim,
            )

        if not (slots["awaiting"] and slots["buffered"]):
            await self._promote_buffered_if_available(job_id)
            claimed = await _finish_despite_cancel(
                SocialImportJobStore.claim_next_queued_photo(
                    self.db,
                    job_id=job_id,
                    user_id=self.user_id,
                ),
                on_claim,
            )
            if claimed:
                return claimed
            if await self._is_job_complete(job_id):
                await self._complete_job(job_id)
                return None

        await self._sync_job_counters(job_id)
        return None

    async def _check_rate_limit_with_pause(
        self,
        job_id: str,
        operation_type: str,
        count: int = 1,
        on_reserved: Callable[[], None] = lambda: None,
    ) -> bool:
        """Atomically reserve quota; if unavailable, pause job and return False.

        ``on_reserved`` also runs when a cancel arrives while the reservation is
        being made, so that the caller can give it back.
        """
        reserved = await _finish_despite_cancel(
            AISettingsService.reserve_usage(
                user_id=self.user_id,
                operation_type=operation_type,
                db=self.db,
                count=count,
            ),
            lambda ok: on_reserved() if ok else None,
        )
        if not reserved:
            await self._pause_for_rate_limit(job_id, operation_type)
            return False
        return True

    def _build_item_dict(
        self,
        item: Dict[str, Any],
        temp_id: str,
        status: SocialImportItemStatus,
        generated_urls: Optional[Dict[str, str]] = None,
        generation_error: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Build an item dictionary with common fields and optional generation results."""
        result: Dict[str, Any] = {
            "temp_id": temp_id,
            "name": self._suggest_item_name(item),
            "category": item.get("category") or "other",
            "sub_category": item.get("sub_category"),
            "colors": item.get("colors") or [],
            "material": item.get("material"),
            "pattern": item.get("pattern"),
            "brand": item.get("brand"),
            "confidence": item.get("confidence") or 0,
            "bounding_box": item.get("bounding_box"),
            "detailed_description": item.get("detailed_description"),
            "source_image_url": item.get("source_image_url"),
            "source_image_storage_path": item.get("source_image_storage_path"),
            "status": status.value,
        }
        if generated_urls:
            result["generated_image_url"] = generated_urls.get("image_url")
            result["generated_thumbnail_url"] = generated_urls.get("thumbnail_url")
            result["generated_storage_path"] = generated_urls.get("storage_path")
        if generation_error:
            result["generation_error"] = generation_error
        return result

    # Stored in photo.metadata from the extraction until the photo is delivered.
    # A run that takes the photo up again (plan limit, provider capacity,
    # restart) reuses it instead of burning a second extraction slot, and knows
    # by the temp ids which items are already made; the
    # source-image reference rides along so re-generation keeps the product
    # reference image (social_import_items has no source-image columns).
    _PENDING_EXTRACTION_KEY = "pending_extraction"

    async def _store_pending_extraction(
        self,
        *,
        job_id: str,
        photo_id: str,
        items: List[Dict[str, Any]],
        source_image_url: Optional[str],
        source_image_storage_path: Optional[str],
    ) -> None:
        """Persist what was extracted from a photo and still has to be made."""
        photo = await SocialImportJobStore.get_photo(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            photo_id=photo_id,
        )
        if not photo:
            return
        metadata = dict(photo.get("metadata") or {})
        metadata[self._PENDING_EXTRACTION_KEY] = {
            "items": items,
            "source_image_url": source_image_url,
            "source_image_storage_path": source_image_storage_path,
        }
        await SocialImportJobStore.update_photo(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            photo_id=photo_id,
            updates={"metadata": metadata},
        )

    async def _store_source_photo(
        self, job_id: str, photo: Dict[str, Any], image_base64: str
    ) -> Dict[str, Any]:
        """Upload the original photo and note it in the photo row.

        The note is what lets a cancel, a reject or the end of the import delete
        the file; a retried photo reuses it instead of uploading a second one.
        """
        keys = ("source_image_url", "source_image_storage_path")
        metadata = photo.get("metadata") or {}
        if metadata.get("source_image_storage_path"):
            return {key: metadata.get(key) for key in keys}
        upload = await StorageService.upload_source_image(
            db=self.db,
            user_id=self.user_id,
            file_data=base64.b64decode(image_base64.split("base64,", 1)[-1]),
            extension=".jpg",
        )
        source = {
            "source_image_url": upload.get("image_url"),
            "source_image_storage_path": upload.get("storage_path"),
        }
        try:
            await SocialImportJobStore.update_photo(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                photo_id=photo["id"],
                updates={"metadata": {**metadata, **source}},
            )
        except Exception:
            await StorageService.cleanup_temp_images(self.db, [upload.get("storage_path")])
            raise
        return source

    async def _process_single_photo(self, job_id: str, photo: Dict[str, Any]) -> None:
        photo_id = photo["id"]
        # Reserved but not used, by operation. Returned once, in the finally:
        # a slot is used up by a provider call, unless the provider was out of
        # capacity or the photo is requeued and will reserve again.
        unused = {OperationType.EXTRACTION: 0, OperationType.GENERATION: 0}
        reserved_on: Dict[str, date] = {}

        def hold(operation: str, count: int, day: date) -> None:
            unused[operation] = count
            reserved_on[operation] = day

        # Generated images no item row refers to yet.
        unsaved_paths: List[str] = []
        extraction_stored = False

        async def store_items(items: List[Dict[str, Any]]) -> None:
            # Rows that are stored despite a cancel keep their images.
            await _finish_despite_cancel(
                SocialImportJobStore.upsert_photo_items(
                    self.db,
                    job_id=job_id,
                    photo_id=photo_id,
                    user_id=self.user_id,
                    items=items,
                ),
                lambda _: unsaved_paths.clear(),
            )

        await self._publish_event(
            job_id,
            "photo_processing_started",
            {
                "job_id": job_id,
                "photo_id": photo_id,
                "ordinal": photo.get("ordinal"),
            },
        )

        try:
            # ---- extraction phase ----
            # A4-03: a photo whose processing was interrupted carries its
            # extraction result in metadata; reuse it so the retry does not
            # re-extract (and does not reserve a second extraction slot).
            photo_metadata = dict(photo.get("metadata") or {})
            pending = photo_metadata.get(self._PENDING_EXTRACTION_KEY)
            source_image_url: Optional[str] = None
            source_image_storage_path: Optional[str] = None
            if isinstance(pending, dict) and pending.get("items"):
                stored = await SocialImportJobStore.list_items_for_photo(
                    self.db, job_id=job_id, photo_id=photo_id, user_id=self.user_id
                )
                made = {i["temp_id"] for i in stored if i.get("generated_storage_path")}
                raw_items: List[Dict[str, Any]] = [
                    dict(item) for item in pending["items"] if item.get("temp_id") not in made
                ]
                # Of the whole photo: the ones already made are in it as well.
                item_count = len({i.get("temp_id") for i in (*stored, *pending["items"])})
                source_image_url = pending.get("source_image_url")
                source_image_storage_path = pending.get("source_image_storage_path")
                logger.info(
                    "Reusing stored extraction for paused photo",
                    job_id=job_id,
                    photo_id=photo_id,
                )
            else:
                if not await self._check_rate_limit_with_pause(
                    job_id,
                    OperationType.EXTRACTION,
                    on_reserved=partial(hold, OperationType.EXTRACTION, 1, utc_today()),
                ):
                    await SocialImportJobStore.update_photo(
                        self.db,
                        job_id=job_id,
                        user_id=self.user_id,
                        photo_id=photo_id,
                        updates={"status": SocialImportPhotoStatus.QUEUED.value},
                    )
                    return

                image_base64 = await SocialScraperService.fetch_photo_as_base64(
                    photo["source_photo_url"]
                )
                extraction_agent = await get_item_extraction_agent(
                    user_id=self.user_id, db=self.db
                )
                async with EXTRACTION_SEMAPHORE:
                    unused[OperationType.EXTRACTION] = 0
                    extraction_result = await extraction_agent.extract_multiple_items(
                        image_base64=image_base64
                    )
                raw_items = extraction_result.get("items") or []
                item_count = len(raw_items)
                if not raw_items:
                    await SocialImportJobStore.update_photo(
                        self.db,
                        job_id=job_id,
                        user_id=self.user_id,
                        photo_id=photo_id,
                        updates={
                            "status": SocialImportPhotoStatus.FAILED.value,
                            "error_message": "No clothing items detected in photo",
                            "processing_completed_at": utcnow_iso(),
                        },
                    )
                    await self._publish_event(
                        job_id,
                        "photo_failed",
                        {
                            "job_id": job_id,
                            "photo_id": photo_id,
                            "error": "No items detected",
                        },
                    )
                    await self._sync_job_counters(job_id)
                    return

                # Persist the source photo once and attach to every item
                # extracted from it, so the image generator can reproduce the
                # exact garment. Best-effort: missing source image degrades to
                # text-only gen.
                try:
                    source = await _finish_despite_cancel(
                        self._store_source_photo(job_id, photo, image_base64)
                    )
                    photo_metadata.update(source)
                    source_image_url = source["source_image_url"]
                    source_image_storage_path = source["source_image_storage_path"]
                except Exception as upload_err:
                    logger.warning(
                        "Source image upload failed in social import; continuing",
                        extra={
                            "job_id": job_id,
                            "photo_id": photo_id,
                            "error": str(upload_err),
                        },
                    )

            # Attach the source-image reference to items that lack one (both
            # the fresh and the reused-extraction paths).
            for item in raw_items:
                item["temp_id"] = item.get("temp_id") or f"item-{uuid.uuid4().hex[:8]}"
                if not item.get("source_image_url"):
                    item["source_image_url"] = source_image_url
                    item["source_image_storage_path"] = source_image_storage_path

            if OperationType.EXTRACTION in reserved_on:
                try:
                    await self._store_pending_extraction(
                        job_id=job_id,
                        photo_id=photo_id,
                        items=raw_items,
                        source_image_url=source_image_url,
                        source_image_storage_path=source_image_storage_path,
                    )
                    extraction_stored = True
                except Exception as store_error:
                    # Only an interruption would need it.
                    logger.warning(
                        "Could not store the extraction of a social import photo",
                        job_id=job_id,
                        photo_id=photo_id,
                        error=str(store_error)[:300],
                    )

            # ---- generation quota reservation ----
            # A4-03: reserve generation BEFORE any generation work. When the
            # user's plan limit is reached the extraction slot is released; the
            # stored extraction keeps the paused photo from re-extracting (and
            # double-burning slots) after the daily reset.
            if raw_items and not await self._check_rate_limit_with_pause(
                job_id,
                OperationType.GENERATION,
                count=len(raw_items),
                on_reserved=partial(
                    hold, OperationType.GENERATION, len(raw_items), utc_today()
                ),
            ):
                if OperationType.EXTRACTION in reserved_on:
                    unused[OperationType.EXTRACTION] = 1
                await SocialImportJobStore.update_photo(
                    self.db,
                    job_id=job_id,
                    user_id=self.user_id,
                    photo_id=photo_id,
                    updates={"status": SocialImportPhotoStatus.QUEUED.value},
                )
                return

            generation_agent = await get_image_generation_agent(
                user_id=self.user_id, db=self.db
            )
            processed_items: List[Dict[str, Any]] = []
            # An item that generated successfully (provider billed) is
            # persisted with its temp image when a later capacity pause
            # interrupts the photo, so it is never re-generated on the retry
            # (backend #15).
            capacity_hit = False
            # Cache the source-photo download by URL: every item on a photo
            # shares the same source_image_url, so fetch it once instead of
            # re-GETting the multi-MB JPEG per item. (Items carrying their own
            # distinct URL are still fetched once each.)
            source_photo_cache: Dict[str, Optional[str]] = {}
            for item in raw_items:
                if self._capacity_exhausted:
                    capacity_hit = True
                    break
                temp_id = item["temp_id"]
                item_description = (
                    item.get("detailed_description")
                    or f"{(item.get('colors') or [''])[0]} {item.get('sub_category') or item.get('category') or 'clothing'}".strip()
                )

                # Resolve this item's source photo via the cache so siblings
                # share one download. The bytes never hit DB storage (kept
                # in-memory only for this call); resolve_product_reference_image
                # then decides whether to use this full photo as-is, crop it to
                # the item's bbox, or drop it entirely - see that function for why.
                src_url = item.get("source_image_url")
                if src_url and src_url not in source_photo_cache:
                    try:
                        source_photo_cache[src_url] = await SocialScraperService.fetch_photo_as_base64(src_url)
                    except (SocialImportError, httpx.HTTPStatusError, httpx.RequestError):
                        # A failed optional reference download (4xx/5xx,
                        # timeout, network error) degrades to text-only
                        # generation; it must not fail the whole photo.
                        source_photo_cache[src_url] = None
                reference_image_base64: Optional[str] = (
                    source_photo_cache.get(src_url) if src_url else None
                )

                reference_image_base64, reference_strategy = await run_image_op(
                    resolve_product_reference_image,
                    reference_image_base64,
                    item.get("bounding_box"),
                    float(item.get("confidence") or 0.0),
                    item_count,
                )
                logger.info(
                    "Resolved product-image reference strategy",
                    extra={
                        "job_id": job_id,
                        "photo_id": photo_id,
                        "temp_id": temp_id,
                        "strategy": reference_strategy,
                        "sibling_count": item_count,
                        "confidence": item.get("confidence"),
                        "has_bounding_box": item.get("bounding_box") is not None,
                    },
                )

                unused[OperationType.GENERATION] -= 1
                try:
                    generated = await generation_agent.generate_product_image(
                        item_description=item_description,
                        category=item.get("category") or "other",
                        sub_category=item.get("sub_category"),
                        colors=item.get("colors") or [],
                        material=item.get("material"),
                        # "transparent" -> flat white prompt + server-side
                        # matte (app/utils/background_removal.py).
                        background="transparent",
                        view_angle="front",
                        include_shadows=False,
                        reference_image=reference_image_base64,
                    )
                    # The provider call succeeded: the item is persisted as
                    # GENERATED below, so a later capacity pause excludes it
                    # from the retry instead of re-billing it (backend #15).
                    image_bytes = base64.b64decode(generated.image_base64)
                    uploaded = await _finish_despite_cancel(
                        StorageService.upload_temp_generated_image(
                            db=self.db,
                            user_id=self.user_id,
                            file_data=image_bytes,
                            source="social-import",
                        ),
                        lambda upload: unsaved_paths.append(upload.get("storage_path")),
                    )
                    processed_items.append(
                        self._build_item_dict(
                            item,
                            temp_id,
                            SocialImportItemStatus.GENERATED,
                            generated_urls={
                                "image_url": uploaded.get("image_url"),
                                "thumbnail_url": uploaded.get("thumbnail_url"),
                                "storage_path": uploaded.get("storage_path"),
                            },
                        )
                    )
                except Exception as generation_error:
                    # A provider quota failure on one item must stop the queue
                    # grinding every remaining photo through the same doomed
                    # generation call: set the capacity flag, break out of the
                    # item loop, and requeue the remainder (already-generated
                    # items are persisted and excluded, so only unattempted/
                    # failed items re-generate on the retry — see the
                    # capacity_hit block below).
                    if (
                        getattr(generation_error, "error_kind", None) == "upstream_quota"
                        and not self._capacity_exhausted
                    ):
                        self._capacity_exhausted = True
                        # A refused call is free, also if a cancel comes now.
                        unused[OperationType.GENERATION] += 1
                        await self._publish_event(
                            job_id,
                            "capacity_exhausted",
                            {
                                "job_id": job_id,
                                "photo_id": photo_id,
                                "error": "AI service capacity exhausted; remaining photos will retry later",
                                "code": "AI_SERVICE_ERROR",
                                "error_kind": "upstream_quota",
                                "retry_after_seconds": getattr(generation_error, "retry_after_seconds", None),
                            },
                        )
                    if self._capacity_exhausted:
                        capacity_hit = True
                        break
                    processed_items.append(
                        self._build_item_dict(
                            item,
                            temp_id,
                            SocialImportItemStatus.FAILED,
                            generation_error=str(generation_error),
                        )
                    )

            if capacity_hit:
                # A4-01: the photo is NOT delivered as failed - store the
                # extraction result and requeue it so the retry re-generates
                # instead of burning a fresh extraction slot on a photo that
                # was already extracted.
                #
                # A4-03: the generation reservation at the top of this photo
                # covered ALL items, but capacity stopped the loop early. Items
                # that ALREADY generated (provider billed + temp image uploaded)
                # are persisted NOW and excluded from the requeue, so the retry
                # re-generates ONLY the unattempted/failed remainder. Each item
                # is generated exactly once, the user's daily generation quota
                # matches actual provider usage, and a first-item outage on a
                # multi-item photo no longer exhausts the allowance without
                # delivering a reviewable result (backend #15).
                generated_temp_ids = {
                    item.get("temp_id")
                    for item in processed_items
                    if item.get("status") == SocialImportItemStatus.GENERATED.value
                }
                remainder = [
                    item
                    for item in raw_items
                    if item.get("temp_id") not in generated_temp_ids
                ]
                unused[OperationType.GENERATION] = len(remainder)
                if processed_items:
                    await store_items(processed_items)
                await self._store_pending_extraction(
                    job_id=job_id,
                    photo_id=photo_id,
                    items=remainder,
                    source_image_url=source_image_url,
                    source_image_storage_path=source_image_storage_path,
                )
                await SocialImportJobStore.update_photo(
                    self.db,
                    job_id=job_id,
                    user_id=self.user_id,
                    photo_id=photo_id,
                    updates={"status": SocialImportPhotoStatus.QUEUED.value},
                )
                await self._sync_job_counters(job_id)
                return

            # Under the lock so a review cannot free or fill the slot in between.
            async with self._job_lock(job_id):
                await store_items(processed_items)

                slots = await SocialImportJobStore.get_slots(
                    self.db, job_id=job_id, user_id=self.user_id
                )
                target_status = (
                    SocialImportPhotoStatus.BUFFERED_READY
                    if slots["awaiting"]
                    else SocialImportPhotoStatus.AWAITING_REVIEW
                )

                # Drop the pending-extraction marker: the photo is delivered.
                photo_metadata.pop(self._PENDING_EXTRACTION_KEY, None)
                updated_photo = await SocialImportJobStore.update_photo(
                    self.db,
                    job_id=job_id,
                    user_id=self.user_id,
                    photo_id=photo_id,
                    updates={
                        "status": target_status.value,
                        "processing_completed_at": utcnow_iso(),
                        "error_message": None,
                        "metadata": photo_metadata,
                    },
                )
                updated_photo = await SocialImportJobStore.get_photo_with_items(
                    self.db,
                    job_id=job_id,
                    photo=updated_photo,
                    user_id=self.user_id,
                )

                event_type = (
                    "photo_buffered_ready"
                    if target_status == SocialImportPhotoStatus.BUFFERED_READY
                    else "photo_ready_for_review"
                )
                await self._publish_event(
                    job_id,
                    event_type,
                    {"job_id": job_id, "photo": updated_photo},
                )
            # The photo is delivered: nothing below may fail it.
            await self._best_effort(
                "sync the counters", job_id, self._sync_job_counters(job_id)
            )
            # A4-01: real progress resets the capacity backoff budget so a
            # later outage starts fresh instead of inheriting old attempts.
            await self._clear_capacity_retry_state(job_id)

        except Exception as e:
            error_kind = getattr(e, "error_kind", None)
            retry_after = getattr(e, "retry_after_seconds", None)
            # Upstream capacity/quota exhaustion is the server's problem ("on
            # us"), not the user's plan limit (which is raised pre-flight as
            # PAUSED_RATE_LIMITED). Stop grinding the remaining photos and tag
            # the event so the UI can say "try again shortly" - never an
            # upgrade. A4-01: do NOT mark the photo FAILED - requeue it so the
            # capped-backoff retry processes it, and release the extraction
            # reservation when its result is not stored (the retry then extracts
            # again and must not double-burn the daily extraction budget).
            if error_kind == "upstream_quota":
                self._capacity_exhausted = True
                await self._publish_event(
                    job_id,
                    "capacity_exhausted",
                    {
                        "job_id": job_id,
                        "photo_id": photo_id,
                        "error": "AI service capacity exhausted; remaining photos will retry later",
                        "code": "AI_SERVICE_ERROR",
                        "error_kind": error_kind,
                        "retry_after_seconds": retry_after,
                    },
                )
                if OperationType.EXTRACTION in reserved_on and not extraction_stored:
                    unused[OperationType.EXTRACTION] = 1
                await SocialImportJobStore.update_photo(
                    self.db,
                    job_id=job_id,
                    user_id=self.user_id,
                    photo_id=photo_id,
                    updates={
                        "status": SocialImportPhotoStatus.QUEUED.value,
                        "error_message": str(e),
                    },
                )
                await self._sync_job_counters(job_id)
                return
            failed = await SocialImportJobStore.update_photo(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                photo_id=photo_id,
                updates={
                    "status": SocialImportPhotoStatus.FAILED.value,
                    "error_message": str(e),
                    "processing_completed_at": utcnow_iso(),
                },
                only_statuses=(SocialImportPhotoStatus.PROCESSING,),
            )
            if failed is None:
                # Delivered before the error; the user may even have reviewed it.
                logger.warning(
                    "Error after a social import photo was delivered",
                    job_id=job_id,
                    photo_id=photo_id,
                    error=str(e)[:300],
                )
                return
            await self._publish_event(
                job_id,
                "photo_failed",
                {
                    "job_id": job_id,
                    "photo_id": photo_id,
                    "error": str(e),
                    "code": "AI_SERVICE_ERROR",
                    "error_kind": error_kind,
                    "retry_after_seconds": retry_after,
                },
            )
            await self._sync_job_counters(job_id)
        finally:
            if unsaved_paths:
                await self._best_effort(
                    "delete undelivered images",
                    job_id,
                    StorageService.cleanup_temp_images(self.db, unsaved_paths),
                )
            for operation, count in unused.items():
                # The release lowers today's counter, so a reservation made
                # before midnight UTC must not be returned after it.
                if count > 0 and reserved_on[operation] == utc_today():
                    await self._best_effort(
                        f"release unused {operation.value} quota",
                        job_id,
                        AISettingsService.release_usage(
                            user_id=self.user_id,
                            operation_type=operation,
                            db=self.db,
                            count=count,
                        ),
                    )

    async def _require_reviewable(
        self, job_id: str, photo_id: str, action: str
    ) -> Dict[str, Any]:
        """The photo, if the user may still approve or reject it; raises otherwise.

        Reviewing a photo that is still processing would be overwritten by its
        result, and rejecting an approved one would discard saved items. A
        cancelled import has no images left to save.
        """
        photo = await SocialImportJobStore.get_photo(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            photo_id=photo_id,
        )
        if not photo:
            raise SocialImportPhotoNotFoundError(photo_id)
        if photo.get("status") not in {s.value for s in _REVIEWABLE_PHOTO_STATUSES}:
            raise SocialImportPhotoStateError(
                f"Only photos awaiting review can be {action}"
            )
        if await self._is_cancelled(job_id):
            raise SocialImportPhotoStateError("This import was cancelled")
        if is_being_saved(photo):
            raise SocialImportPhotoStateError(_BEING_SAVED)
        return photo

    async def approve_photo(self, job_id: str, photo_id: str) -> Dict[str, Any]:
        async with self._job_lock(job_id):
            photo = await self._require_reviewable(job_id, photo_id, "approved")
            unmarked = dict(photo.get("metadata") or {})
            unmarked.pop(SAVING_SINCE_KEY, None)
            marked = {**photo, "metadata": {**unmarked, SAVING_SINCE_KEY: utcnow_iso()}}
            try:
                await self._begin_saving(job_id, photo, marked)
                saved_items = await self._save_items(job_id, photo_id)
                approved = {
                    "status": SocialImportPhotoStatus.APPROVED.value,
                    "reviewed_at": utcnow_iso(),
                    "metadata": unmarked,
                }
                await self._write_review(job_id, marked, approved)
            except BaseException:
                # Also when the mark failed: it may be stored, its answer lost.
                await self._best_effort(
                    "end the approval",
                    job_id,
                    with_retry(
                        lambda: self._write_review(job_id, marked, {"metadata": unmarked}),
                        max_retries=3,
                        initial_delay=self.UNMARK_RETRY_DELAY_SECONDS,
                    ),
                )
                raise
            finally:
                # A cancel on another instance left these images to us.
                await self._best_effort(
                    "clean up", job_id, self._clean_up_if_cancelled(job_id)
                )

            await self._publish_event(
                job_id,
                "photo_approved",
                {
                    "job_id": job_id,
                    "photo_id": photo_id,
                    "saved_count": len(saved_items),
                },
            )

            await self._promote_buffered_if_available(job_id)
            await self._sync_job_counters(job_id)

        await self.schedule_job(self, job_id)
        return {"saved_count": len(saved_items), "saved_items": saved_items}

    async def _begin_saving(
        self, job_id: str, photo: Dict[str, Any], marked: Dict[str, Any]
    ) -> None:
        """Mark the photo as being saved, unless the import was cancelled.

        Mark first, then read the job; a cancel writes the job first, then reads
        the marks. So at least one of the two sees the other.
        """
        # Not left to land after the mark was taken off again.
        if not await _finish_despite_cancel(
            self._write_review(job_id, photo, {"metadata": marked["metadata"]})
        ):
            raise SocialImportPhotoStateError(_BEING_SAVED)
        if await self._is_cancelled(job_id):
            raise SocialImportPhotoStateError("This import was cancelled")

    async def _write_review(
        self, job_id: str, photo: Dict[str, Any], updates: Dict[str, Any]
    ) -> bool:
        """Update a photo that is up for review, unless an approval has marked
        it since ``photo`` was read or has replaced the mark in there."""
        written = await SocialImportJobStore.update_photo(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            photo_id=photo["id"],
            updates=updates,
            only_statuses=_REVIEWABLE_PHOTO_STATUSES,
            only_mark_of=photo,
        )
        return written is not None

    async def _is_cancelled(self, job_id: str) -> bool:
        job = await SocialImportJobStore.get_job(
            self.db, job_id=job_id, user_id=self.user_id
        )
        return bool(job) and job.get("status") == SocialImportJobStatus.CANCELLED.value

    async def _clean_up_if_cancelled(self, job_id: str) -> None:
        if await self._is_cancelled(job_id):
            await self._clean_up_ended_job(job_id)

    async def _save_items(self, job_id: str, photo_id: str) -> List[Dict[str, Any]]:
        """Put the photo's items that are up for review into the wardrobe.

        Returns all its saved items, also those of an earlier attempt. Raises
        when some could not be saved: they stay up for review with the photo.
        """
        scope = {"job_id": job_id, "photo_id": photo_id, "user_id": self.user_id}
        unsaved = {s.value for s in _UNSAVED_ITEM_STATUSES}
        for item in await SocialImportJobStore.list_items_for_photo(self.db, **scope):
            if item.get("status") not in unsaved:
                continue
            row = {**scope, "item_id": item["id"]}
            try:
                saved_item_id = await self._save_item_from_social_item(item)
                if saved_item_id:
                    await SocialImportJobStore.update_item(
                        self.db,
                        **row,
                        updates={
                            "status": SocialImportItemStatus.SAVED.value,
                            "saved_item_id": saved_item_id,
                            "generation_error": None,
                        },
                    )
            except Exception as save_error:
                logger.warning(
                    "Failed to save approved social import item",
                    error=str(save_error),
                    **row,
                )
                await self._best_effort(
                    "note the failed save",
                    job_id,
                    SocialImportJobStore.update_item(
                        self.db,
                        **row,
                        updates={"generation_error": f"Save failed: {save_error}"},
                        only_statuses=_UNSAVED_ITEM_STATUSES,
                    ),
                )

        # The rows decide, not the errors: an answer may have been lost, or an
        # approval on another instance may have saved the item meanwhile.
        items = await SocialImportJobStore.list_items_for_photo(self.db, **scope)
        saved = [i for i in items if i["status"] == SocialImportItemStatus.SAVED.value]
        failed = [
            i for i in items if i["status"] in unsaved and i.get("generated_storage_path")
        ]
        # Only now: until SAVED is written, a new approval needs the image.
        await StorageService.cleanup_temp_images(
            self.db,
            [i["generated_storage_path"] for i in saved if i.get("generated_storage_path")],
        )
        if failed:
            raise ServiceError(
                f"{len(failed)} of {len(failed) + len(saved)} items could not be saved. "
                "Please approve the photo again, or reject it to leave them out.",
                "social_import",
            )
        return [
            {"id": i["saved_item_id"], "category": i.get("category")}
            for i in saved
            if i.get("saved_item_id")
        ]

    async def reject_photo(self, job_id: str, photo_id: str) -> Dict[str, Any]:
        async with self._job_lock(job_id):
            photo = await self._require_reviewable(job_id, photo_id, "rejected")
            # Rejected first, files second: an approval on another instance has
            # either left its mark in the row by now or will find it rejected.
            rejected = {
                "status": SocialImportPhotoStatus.REJECTED.value,
                "reviewed_at": utcnow_iso(),
            }
            if not await self._write_review(job_id, photo, rejected):
                raise SocialImportPhotoStateError(_BEING_SAVED)
            items = await SocialImportJobStore.list_items_for_photo(
                self.db,
                job_id=job_id,
                photo_id=photo_id,
                user_id=self.user_id,
            )
            await SocialImportJobStore.discard_items_for_photo(
                self.db, job_id=job_id, photo_id=photo_id, user_id=self.user_id
            )
            source_path = (photo.get("metadata") or {}).get("source_image_storage_path")
            await self._delete_images(
                job_id,
                [i["generated_storage_path"] for i in items if i.get("generated_storage_path")],
                [source_path] if source_path else [],
            )

            await self._publish_event(
                job_id,
                "photo_rejected",
                {"job_id": job_id, "photo_id": photo_id},
            )

            await self._promote_buffered_if_available(job_id)
            await self._sync_job_counters(job_id)

        await self.schedule_job(self, job_id)
        return {"rejected": True}

    async def patch_item(
        self,
        job_id: str,
        photo_id: str,
        item_id: str,
        updates: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Edit an item that is still up for review; None when there is none.

        A saved or discarded item is final. A failed one has no image to save:
        installed mobile apps let the user edit it, but it must stay failed.
        """
        async with self._job_lock(job_id):
            for only_statuses, status in (
                (_UNSAVED_ITEM_STATUSES, {"status": SocialImportItemStatus.EDITED.value}),
                ((SocialImportItemStatus.FAILED,), {}),
            ):
                updated = await SocialImportJobStore.update_item(
                    self.db,
                    job_id=job_id,
                    photo_id=photo_id,
                    item_id=item_id,
                    user_id=self.user_id,
                    updates={**updates, **status},
                    only_statuses=only_statuses,
                )
                if updated:
                    return updated
            items = await SocialImportJobStore.list_items_for_photo(
                self.db, job_id=job_id, photo_id=photo_id, user_id=self.user_id
            )
        if any(item["id"] == item_id for item in items):
            raise SocialImportPhotoStateError("This item can no longer be edited")
        return None

    async def cancel_job(self, job_id: str) -> bool:
        """Cancel a live job; False when it had already finished.

        Nothing waits before the status write and the task cancel, so provider
        work stops at once. Cleanup then takes the lock: a review that was
        already saving items finishes first and keeps its images.
        """
        cancelled = await SocialImportJobStore.set_job_status(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            status=SocialImportJobStatus.CANCELLED,
            completed=True,
            exclude_statuses=TERMINAL_JOB_STATUSES,
        )
        if cancelled is None:
            job = await SocialImportJobStore.get_job(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
            )
            if not job:
                raise SocialImportJobNotFoundError(job_id)
            if job.get("status") == SocialImportJobStatus.CANCELLED.value:
                # The first cancel may have died before its cleanup.
                async with self._job_lock(job_id):
                    await self._clean_up_cancelled_job(job_id)
            return False
        await self.cancel_scheduled_job(job_id)
        async with self._job_lock(job_id):
            await self._clean_up_cancelled_job(job_id)
            await self._publish_event(
                job_id,
                "job_cancelled",
                {"job_id": job_id},
            )
        return True

    async def _clean_up_cancelled_job(self, job_id: str) -> None:
        """Clean up, and once more if a photo was left to an approval that may
        be dead. A live one cleans up itself when it ends."""

        async def repeat_when_marks_expire() -> None:
            photos = await SocialImportJobStore.list_photos(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                statuses=_REVIEWABLE_PHOTO_STATUSES,
            )
            if any(is_being_saved(photo) for photo in photos):
                self._spawn_background(self._clean_up_after_dead_approval(job_id))

        await self._clean_up_ended_job(job_id)
        await self._best_effort(
            "look for unfinished approvals", job_id, repeat_when_marks_expire()
        )

    async def _clean_up_after_dead_approval(self, job_id: str) -> None:
        await asyncio.sleep(SAVING_TIMEOUT_SECONDS + 60)
        async with self._job_lock(job_id):
            await self._clean_up_ended_job(job_id)

    async def _require_live_job(self, job_id: str) -> Dict[str, Any]:
        """The job, unless it has ended. Hold the job lock to store credentials:
        a cancel deletes them under it, after it has written its status."""
        job = await SocialImportJobStore.get_job(
            self.db, job_id=job_id, user_id=self.user_id
        )
        if not job:
            raise SocialImportJobNotFoundError(job_id)
        if job.get("status") in _TERMINAL_JOB_VALUES:
            raise SocialImportError(
                "Cannot accept authentication for a job in terminal state"
            )
        return job

    async def _purge_credentials_after_expiry(self, job_id: str) -> None:
        """Nobody ends an import that was abandoned at the sign-in step."""
        await asyncio.sleep(max(5, settings.SOCIAL_IMPORT_AUTH_SESSION_TTL_MINUTES) * 60 + 60)
        await self._delete_expired_credentials(job_id)

    async def _delete_expired_credentials(self, job_id: str) -> None:
        await self._best_effort(
            "delete expired credentials",
            job_id,
            SocialAuthService.cleanup_expired_sessions(self.db),
        )

    async def store_account_choice(self, job_id: str, **session: Any) -> None:
        """Keep the OAuth token while the user picks one of several accounts."""
        async with self._job_lock(job_id):
            await self._require_live_job(job_id)
            await SocialAuthService.store_selection_pending_session(
                self.db, job_id=job_id, user_id=self.user_id, **session
            )
            self._spawn_background(self._purge_credentials_after_expiry(job_id))

    async def accept_auth(
        self,
        job_id: str,
        auth_type: str,
        payload: Dict[str, Any],
    ) -> None:
        """Accept OAuth or scraper authentication and resume the job."""
        async with self._job_lock(job_id):
            job = await self._require_live_job(job_id)
            job_status = job.get("status")

            if auth_type == "oauth":
                await SocialAuthService.store_oauth_session(
                    self.db,
                    job_id=job_id,
                    user_id=self.user_id,
                    provider_access_token=payload["provider_access_token"],
                    provider_refresh_token=payload.get("provider_refresh_token"),
                    provider_user_id=payload.get("provider_user_id"),
                    provider_page_access_token=payload.get("provider_page_access_token"),
                    provider_page_id=payload.get("provider_page_id"),
                    provider_username=payload.get("provider_username"),
                    expires_at=payload.get("expires_at"),
                )
            else:  # scraper
                existing_session = await SocialAuthService.get_active_session(
                    self.db,
                    job_id=job_id,
                    user_id=self.user_id,
                )
                existing_payload = (existing_session or {}).get("session_payload") or {}
                await SocialAuthService.store_scraper_session(
                    self.db,
                    job_id=job_id,
                    user_id=self.user_id,
                    username=payload["username"],
                    password=payload["password"],
                    otp_code=payload.get("otp_code"),
                    two_factor_identifier=payload.get("two_factor_identifier")
                    or existing_payload.get("two_factor_identifier"),
                    sessionid=existing_payload.get("sessionid"),
                    csrftoken=existing_payload.get("csrftoken"),
                    ds_user_id=existing_payload.get("ds_user_id"),
                )

            self._spawn_background(self._purge_credentials_after_expiry(job_id))
            if job_status != SocialImportJobStatus.AWAITING_AUTH.value:
                # A discovery that is still running picks the session up
                # before it would ask for one (see _signed_in_again).
                await self._publish_event(
                    job_id,
                    "auth_accepted",
                    {"job_id": job_id, "auth_type": auth_type, "resumed": False},
                )
                return

            cleared_metadata = dict(job.get("metadata") or {})
            for key in (
                "auth_reason",
                "auth_message",
                "two_factor_identifier",
                "checkpoint_url",
            ):
                cleared_metadata.pop(key, None)

            updated = await SocialImportJobStore.update_job(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                updates={
                    "status": SocialImportJobStatus.PROCESSING.value,
                    "auth_required": False,
                    "metadata": cleared_metadata,
                },
                exclude_statuses=TERMINAL_JOB_STATUSES,
            )
            if not updated:
                raise SocialImportJobNotFoundError(job_id)

            await self._publish_event(
                job_id,
                "auth_accepted",
                {"job_id": job_id, "auth_type": auth_type},
            )
        await self.schedule_job(self, job_id)

    async def _signed_in_again(
        self, job_id: str, used_session: Optional[Dict[str, Any]]
    ) -> bool:
        """Whether the user submitted other credentials than ``used_session``."""
        current = await SocialAuthService.get_active_session(
            self.db, job_id=job_id, user_id=self.user_id
        )
        return current is not None and current.get("encrypted_session_blob") != (
            used_session or {}
        ).get("encrypted_session_blob")

    async def _recover_stale_job_if_needed(self, job: Dict[str, Any]) -> bool:
        """Recover a job left in `processing`/`discovering` by a dead process,
        or handed back by one that shut down (see ``_nobody_works_on``).

        Least-destructive option (documented): the job is NOT failed. Stuck
        photos are requeued to `queued` (they will be claimed and processed
        again), and the job is reset to its pre-run state -- discovery not
        completed -> `created`, so run() re-enters discovery and resumes from
        the persisted ``discovery_cursor`` metadata; discovery completed ->
        stays `processing`, so run() re-drives the queue. Returns True when a
        recovery was applied and the job was re-scheduled.
        """
        status = job.get("status")
        if status not in {
            SocialImportJobStatus.PROCESSING.value,
            SocialImportJobStatus.DISCOVERING.value,
        }:
            return False

        parsed = parse_utc_datetime(job.get("updated_at"))
        stale = (
            parsed is not None
            and (utcnow() - parsed).total_seconds() >= self.STALE_JOB_THRESHOLD_SECONDS
        )
        # First without the lock, which an approval may hold for a while.
        if not stale and not await self._nobody_works_on(job):
            return False

        job_id = job["id"]
        async with self._job_lock(job_id):
            # A live run owns its photos, however slow its provider call is.
            if self._has_live_run(job_id):
                return False
            slots = await SocialImportJobStore.get_slots(
                self.db, job_id=job_id, user_id=self.user_id
            )
            if await self._waits_for_review(job, slots):
                return False
            if not stale and slots["processing"]:
                return False
            # Claim the job first. A refused write means the job has moved on, so
            # no photo is requeued and nothing is rescheduled.
            claim_status = (
                SocialImportJobStatus.PROCESSING.value
                if job.get("discovery_completed")
                else SocialImportJobStatus.CREATED.value
            )
            claimed = await SocialImportJobStore.update_job(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                updates={"status": claim_status},
                exclude_statuses=set(SocialImportJobStatus)
                - {SocialImportJobStatus(status)},
            )
            if claimed is None:
                return False
            # Requeue photos stuck in `processing` so the next run claims them
            # again instead of treating them as an in-flight slot forever. In a
            # job that is not stale, another server has just claimed them.
            stuck_photos = [] if not stale else await SocialImportJobStore.list_photos(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                statuses=[SocialImportPhotoStatus.PROCESSING],
            )
            for photo in stuck_photos:
                await SocialImportJobStore.update_photo(
                    self.db,
                    job_id=job_id,
                    user_id=self.user_id,
                    photo_id=photo["id"],
                    updates={
                        "status": SocialImportPhotoStatus.QUEUED.value,
                        "error_message": "Interrupted by a service restart; queued for retry",
                        "processing_started_at": None,
                    },
                )
            if stuck_photos:
                logger.info(
                    "Recovered photos stuck in processing",
                    job_id=job_id,
                    user_id=self.user_id,
                    count=len(stuck_photos),
                )

            await self._publish_event(
                job_id,
                "job_updated",
                {
                    "job_id": job_id,
                    "status": SocialImportJobStatus.CREATED.value
                    if not job.get("discovery_completed")
                    else SocialImportJobStatus.PROCESSING.value,
                    "message": "Import was interrupted; resuming from where it stopped",
                },
            )
            logger.warning(
                "Recovering stale social import job",
                job_id=job_id,
                user_id=self.user_id,
                status=status,
                stuck_photos=len(stuck_photos),
            )
            await self.schedule_job(self, job_id)
            return True

    async def _nobody_works_on(self, job: Dict[str, Any]) -> bool:
        """Whether the job has work left, but no photo is being processed.

        A run that was shut down leaves this behind. So does, for a moment, one
        on another server between two photos; the claims then decide which of
        the two goes on. Not a job that waits for its capacity retry.
        """
        if (
            job.get("status") != SocialImportJobStatus.PROCESSING.value
            or not job.get("discovery_completed")
            or self._has_live_run(job["id"])
            or "capacity_retry_attempts" in (job.get("metadata") or {})
        ):
            return False
        slots = await SocialImportJobStore.get_slots(
            self.db, job_id=job["id"], user_id=self.user_id
        )
        return not slots["processing"] and not await self._waits_for_review(job, slots)

    async def _waits_for_review(
        self, job: Dict[str, Any], slots: Dict[str, Optional[Dict[str, Any]]]
    ) -> bool:
        """Whether only the user can move the job on: a photo awaits review and
        nothing behind it could be prepared meanwhile."""
        if not slots["awaiting"] or slots["processing"]:
            return False
        return bool(slots["buffered"]) or not await SocialImportJobStore.list_photos(
            self.db,
            job_id=job["id"],
            user_id=self.user_id,
            statuses=[SocialImportPhotoStatus.QUEUED],
            limit=1,
        )

    async def get_status(self, job_id: str) -> Dict[str, Any]:
        job = await SocialImportJobStore.get_job(
            self.db, job_id=job_id, user_id=self.user_id
        )
        if not job:
            raise SocialImportJobNotFoundError(job_id)

        # A4-04: jobs stuck in `processing`/`discovering` by a crashed or
        # restarted process never resume on their own. get_status is the
        # recovery trigger (every SSE connect and poll lands here): stale
        # jobs get their stuck photos requeued and are re-scheduled from
        # their pre-run state; one handed back by a shutdown goes on at once. run() itself re-drives whatever state it
        # finds, so once a run is scheduled the job recovers naturally.
        if await self._recover_stale_job_if_needed(job):
            job = await SocialImportJobStore.get_job(
                self.db, job_id=job_id, user_id=self.user_id
            )
            if not job:
                raise SocialImportJobNotFoundError(job_id)

        if job.get("status") == SocialImportJobStatus.PAUSED_RATE_LIMITED.value:
            resumed = await self._try_resume_rate_limited_job(job_id)
            if resumed:
                job = await SocialImportJobStore.get_job(
                    self.db, job_id=job_id, user_id=self.user_id
                )
                if not job:
                    raise SocialImportJobNotFoundError(job_id)

        slots = await SocialImportJobStore.get_slots(
            self.db, job_id=job_id, user_id=self.user_id
        )
        awaiting = await SocialImportJobStore.get_photo_with_items(
            self.db,
            job_id=job_id,
            photo=slots["awaiting"],
            user_id=self.user_id,
        )
        buffered = await SocialImportJobStore.get_photo_with_items(
            self.db,
            job_id=job_id,
            photo=slots["buffered"],
            user_id=self.user_id,
        )
        processing = await SocialImportJobStore.get_photo_with_items(
            self.db,
            job_id=job_id,
            photo=slots["processing"],
            user_id=self.user_id,
        )
        counts = await SocialImportJobStore.count_by_status(
            self.db, job_id=job_id, user_id=self.user_id
        )
        metadata = dict(job.get("metadata") or {})

        return {
            "id": job["id"],
            "status": job["status"],
            "platform": job["platform"],
            "source_url": job["source_url"],
            "normalized_url": job["normalized_url"],
            "total_photos": job.get("total_photos") or 0,
            "discovered_photos": job.get("discovered_photos") or 0,
            "processed_photos": job.get("processed_photos") or 0,
            "approved_photos": job.get("approved_photos") or 0,
            "rejected_photos": job.get("rejected_photos") or 0,
            "failed_photos": job.get("failed_photos") or 0,
            "auth_required": bool(job.get("auth_required")),
            "discovery_completed": bool(job.get("discovery_completed")),
            "error_message": job.get("error_message"),
            "auth_reason": metadata.get("auth_reason"),
            "two_factor_identifier": metadata.get("two_factor_identifier"),
            "checkpoint_url": metadata.get("checkpoint_url"),
            "awaiting_review_photo": awaiting,
            "buffered_photo": buffered,
            "processing_photo": processing,
            "queued_count": counts.get(SocialImportPhotoStatus.QUEUED.value, 0),
        }

    async def _persist_scraper_session_from_payload(
        self,
        *,
        job_id: str,
        auth_session: Optional[Dict[str, Any]],
    ) -> None:
        """Persist newly acquired scraper cookies/ids so discovery can resume without relogin."""
        if not auth_session:
            return
        payload = (auth_session or {}).get("session_payload") or {}
        username = payload.get("username")
        password = payload.get("password")
        if not username or not password:
            return

        # Persist only when we have auth-session artifacts worth keeping.
        if not any(payload.get(key) for key in ("sessionid", "csrftoken", "ds_user_id", "two_factor_identifier")):
            return

        try:
            await SocialAuthService.store_scraper_session(
                self.db,
                job_id=job_id,
                user_id=self.user_id,
                username=username,
                password=password,
                otp_code=payload.get("otp_code"),
                two_factor_identifier=payload.get("two_factor_identifier"),
                sessionid=payload.get("sessionid"),
                csrftoken=payload.get("csrftoken"),
                ds_user_id=payload.get("ds_user_id"),
            )
        except Exception as persist_error:
            logger.warning(
                "Failed to persist refreshed scraper session payload",
                job_id=job_id,
                user_id=self.user_id,
                error=str(persist_error),
            )

    async def _promote_buffered_if_available(self, job_id: str) -> None:
        slots = await SocialImportJobStore.get_slots(
            self.db, job_id=job_id, user_id=self.user_id
        )
        if slots["awaiting"] or not slots["buffered"]:
            return

        promoted = await SocialImportJobStore.update_photo(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            photo_id=slots["buffered"]["id"],
            updates={"status": SocialImportPhotoStatus.AWAITING_REVIEW.value},
        )
        promoted = await SocialImportJobStore.get_photo_with_items(
            self.db,
            job_id=job_id,
            photo=promoted,
            user_id=self.user_id,
        )
        await self._publish_event(
            job_id,
            "photo_ready_for_review",
            {"job_id": job_id, "photo": promoted},
        )

    async def _sync_job_counters(self, job_id: str) -> None:
        counts = await SocialImportJobStore.count_by_status(
            self.db, job_id=job_id, user_id=self.user_id
        )
        total_processed = (
            counts.get(SocialImportPhotoStatus.AWAITING_REVIEW.value, 0)
            + counts.get(SocialImportPhotoStatus.BUFFERED_READY.value, 0)
            + counts.get(SocialImportPhotoStatus.APPROVED.value, 0)
            + counts.get(SocialImportPhotoStatus.REJECTED.value, 0)
            + counts.get(SocialImportPhotoStatus.FAILED.value, 0)
            + counts.get(SocialImportPhotoStatus.PROCESSING.value, 0)
        )

        await SocialImportJobStore.update_job(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            updates={
                "processed_photos": total_processed,
                "approved_photos": counts.get(
                    SocialImportPhotoStatus.APPROVED.value, 0
                ),
                "rejected_photos": counts.get(
                    SocialImportPhotoStatus.REJECTED.value, 0
                ),
                "failed_photos": counts.get(SocialImportPhotoStatus.FAILED.value, 0),
                "total_photos": sum(counts.values()),
            },
        )

        await self._publish_event(
            job_id,
            "job_updated",
            {
                "job_id": job_id,
                "processed_photos": total_processed,
                "approved_photos": counts.get(
                    SocialImportPhotoStatus.APPROVED.value, 0
                ),
                "rejected_photos": counts.get(
                    SocialImportPhotoStatus.REJECTED.value, 0
                ),
                "failed_photos": counts.get(SocialImportPhotoStatus.FAILED.value, 0),
                "queued_count": counts.get(SocialImportPhotoStatus.QUEUED.value, 0),
            },
        )

    async def _pause_for_rate_limit(self, job_id: str, operation_type: str) -> None:
        message = self._build_rate_limit_pause_message(operation_type)
        paused = await SocialImportJobStore.set_job_status(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            status=SocialImportJobStatus.PAUSED_RATE_LIMITED,
            error_message=message,
            exclude_statuses=TERMINAL_JOB_STATUSES,
        )
        if paused is None:
            # Terminal guard refused the write: no rate_limit_paused event.
            return
        await self._publish_event(
            job_id,
            "rate_limit_paused",
            {
                "job_id": job_id,
                "status": SocialImportJobStatus.PAUSED_RATE_LIMITED.value,
                "operation_type": operation_type,
                "message": message,
            },
        )

    async def _try_resume_rate_limited_job(self, job_id: str) -> bool:
        # Until the run has ended it is still putting the photo back.
        if self._has_live_run(job_id):
            return False
        # Resuming with less quota than the next photo needs would only pause the
        # job again, on every status read.
        queued = await SocialImportJobStore.list_photos(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            statuses=[SocialImportPhotoStatus.QUEUED],
            limit=1,
        )
        metadata = (queued[0].get("metadata") if queued else None) or {}
        extracted = (metadata.get(self._PENDING_EXTRACTION_KEY) or {}).get("items")
        needed = {
            OperationType.EXTRACTION: 0 if extracted else 1,
            OperationType.GENERATION: len(extracted) if extracted else 1,
        }
        for operation, count in needed.items():
            if not count:
                continue
            check = await AISettingsService.check_rate_limit(
                user_id=self.user_id,
                operation_type=operation,
                db=self.db,
                count=count,
            )
            if not check.get("allowed"):
                return False

        updated = await SocialImportJobStore.update_job(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            updates={
                "status": SocialImportJobStatus.PROCESSING.value,
                "error_message": None,
            },
            # Only one of two concurrent status reads may resume it.
            exclude_statuses=set(SocialImportJobStatus)
            - {SocialImportJobStatus.PAUSED_RATE_LIMITED},
        )
        if not updated:
            return False

        await self._publish_event(
            job_id,
            "job_updated",
            {
                "job_id": job_id,
                "status": SocialImportJobStatus.PROCESSING.value,
                "message": "Daily limit reset detected. Resuming queued social import photos.",
            },
        )
        await self.schedule_job(self, job_id)
        return True

    @staticmethod
    def _build_rate_limit_pause_message(operation_type: str) -> str:
        op = operation_type.replace("_", " ")
        return (
            f"Daily {op} limit reached. Remaining photos stay queued and will auto-resume "
            "after the next daily reset. Refer friends to get Pro for free or upgrade to Pro "
            "for higher limits."
        )

    async def _is_job_complete(self, job_id: str) -> bool:
        job = await SocialImportJobStore.get_job(
            self.db, job_id=job_id, user_id=self.user_id
        )
        if not job:
            return False
        if not job.get("discovery_completed"):
            return False

        counts = await SocialImportJobStore.count_by_status(
            self.db, job_id=job_id, user_id=self.user_id
        )
        return (
            counts.get(SocialImportPhotoStatus.QUEUED.value, 0) == 0
            and counts.get(SocialImportPhotoStatus.PROCESSING.value, 0) == 0
            and counts.get(SocialImportPhotoStatus.AWAITING_REVIEW.value, 0) == 0
            and counts.get(SocialImportPhotoStatus.BUFFERED_READY.value, 0) == 0
        )

    async def _complete_job(self, job_id: str) -> None:
        await self._sync_job_counters(job_id)
        await self._clear_capacity_retry_state(job_id)
        marked = await SocialImportJobStore.set_job_status(
            self.db,
            job_id=job_id,
            user_id=self.user_id,
            status=SocialImportJobStatus.COMPLETED,
            completed=True,
            exclude_statuses=TERMINAL_JOB_STATUSES,
        )
        if marked is None:
            # Terminal guard refused the write: keep artifacts, publish nothing.
            return
        await self._clean_up_ended_job(job_id)
        await self._publish_event(
            job_id,
            "job_completed",
            {"job_id": job_id, "status": SocialImportJobStatus.COMPLETED.value},
        )

    async def _save_item_from_social_item(
        self, social_item: Dict[str, Any]
    ) -> Optional[str]:
        storage_path = social_item.get("generated_storage_path")
        if not storage_path:
            return None

        # The wardrobe item takes the id of the import item, so an approval that
        # is repeated after a failure finds what the first one saved.
        item_id = social_item["id"]
        if await self._has_image(item_id):
            return item_id

        promoted = await StorageService.copy_temp_image_to_item(
            db=self.db,
            user_id=self.user_id,
            temp_storage_path=storage_path,
            filename_hint=f"{social_item.get('temp_id') or 'generated'}.png",
        )

        metadata = social_item.get("metadata") or {}
        now_iso = utcnow_iso()
        item_data = {
            "id": item_id,
            "user_id": self.user_id,
            "name": social_item.get("name") or "Imported Item",
            "category": social_item.get("category") or "other",
            "sub_category": social_item.get("sub_category"),
            "brand": social_item.get("brand"),
            "colors": social_item.get("colors") or [],
            "style": None,
            "material": social_item.get("material"),
            "materials": [],
            "pattern": social_item.get("pattern"),
            "seasonal_tags": [],
            "occasion_tags": [],
            "size": None,
            "price": None,
            "purchase_date": None,
            "purchase_location": None,
            "tags": ["social-import"],
            "notes": "Imported from social profile",
            "condition": "clean",
            "is_favorite": False,
            "usage_times_worn": 0,
            "usage_last_worn": None,
            "cost_per_wear": None,
            # Persist the source photo reference so re-generation, audit, and
            # UI can fetch the original garment photo later.
            "source_image_url": metadata.get("source_image_url"),
            "source_image_storage_path": metadata.get("source_image_storage_path"),
            "created_at": now_iso,
            "updated_at": now_iso,
            "is_deleted": False,
        }

        image_data = {
            "id": str(uuid.uuid5(uuid.NAMESPACE_OID, f"{item_id}/image")),
            "item_id": item_id,
            "image_url": promoted["image_url"],
            "thumbnail_url": promoted["thumbnail_url"],
            "storage_path": promoted["storage_path"],
            "is_primary": True,
            "width": None,
            "height": None,
            "created_at": now_iso,
        }
        await self._insert_item_with_image(item_data, image_data)

        reserved_on = utc_today()
        reserved = embedding_stored = False
        try:
            reserved = await AISettingsService.reserve_usage(
                user_id=self.user_id,
                operation_type=OperationType.EMBEDDING,
                db=self.db,
            )
            if reserved:
                embedding = await AIService.generate_item_embedding(
                    {**item_data, "images": [image_data]}
                )
                if embedding:
                    vector_service = get_vector_service()
                    await vector_service.upsert_item(
                        item_id=item_id,
                        embedding=embedding,
                        metadata={
                            "user_id": self.user_id,
                            "category": item_data["category"],
                            "colors": item_data["colors"],
                            "brand": item_data.get("brand") or "",
                            "name": item_data["name"],
                        },
                    )
                    embedding_stored = True
        except Exception as e:
            logger.debug(
                "Failed to generate or store embedding for imported item (best-effort, continuing)",
                user_id=self.user_id,
                item_id=item_id,
                error=str(e)[:300],
            )
        finally:
            if reserved and not embedding_stored:
                await release_embedding_reservation(
                    self.user_id, self.db, reserved_on=reserved_on
                )

        return item_id

    async def _has_image(self, item_id: str) -> bool:
        result = await asyncio.to_thread(
            self.db.table("item_images").select("id").eq("item_id", item_id).limit(1).execute
        )
        return bool(result.data)

    async def _insert_item_with_image(
        self, item_data: Dict[str, Any], image_data: Dict[str, Any]
    ) -> None:
        """Insert both rows or neither. Never overwrites a row that is there."""
        try:
            for table, row in (("items", item_data), ("item_images", image_data)):
                await asyncio.to_thread(
                    self.db.table(table)
                    .upsert(row, on_conflict="id", ignore_duplicates=True)
                    .execute
                )
        except Exception:
            if await self._has_image(item_data["id"]):
                return  # Written; only the answer was lost.
            await asyncio.to_thread(
                self.db.table("items")
                .delete()
                .eq("id", item_data["id"])
                .eq("user_id", self.user_id)
                .execute
            )
            await StorageService.cleanup_temp_images(self.db, [image_data["storage_path"]])
            raise

    @staticmethod
    def _suggest_item_name(item: Dict[str, Any]) -> str:
        parts: List[str] = []
        colors = item.get("colors") or []
        if colors:
            parts.append(str(colors[0]).capitalize())
        sub_category = item.get("sub_category")
        category = item.get("category")
        if sub_category:
            parts.append(str(sub_category).replace("_", " ").title())
        elif category:
            parts.append(str(category).replace("_", " ").title())
        return " ".join(parts) or "Imported Item"
