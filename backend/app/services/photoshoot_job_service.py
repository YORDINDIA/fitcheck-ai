"""
Photoshoot Job Service.

Manages in-memory photoshoot generation jobs for SSE streaming.
Jobs are stored in process memory and auto-expire quickly to limit OOM risk.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Set
from uuid import uuid4

from app.core.logging_config import get_context_logger
from app.models.photoshoot import PhotoshootJobStatus
from app.services.in_memory_job_service import InMemoryJobService
from app.services.job_persistence import JobPersistenceStore
from app.utils.datetime_util import utcnow, utcnow_iso
from app.utils.process_metrics import estimate_base64_mb

logger = get_context_logger(__name__)

MAX_CONCURRENT_PHOTOSHOOT_JOBS = 2

# Terminal statuses are final: a late status write from a pipeline phase that
# is still unwinding (e.g. a consumer flipping to PROCESSING after the user
# cancelled) must not overwrite them. Same guard as BatchJobService.
_TERMINAL_STATUSES = frozenset({
    PhotoshootJobStatus.COMPLETE,
    PhotoshootJobStatus.CANCELLED,
    PhotoshootJobStatus.FAILED,
})


def _build_persisted_payload(
    job: "PhotoshootJob",
    *,
    status: Optional[PhotoshootJobStatus] = None,
    error_message: Optional[str] = None,
) -> Dict[str, Any]:
    """Durable summary row for a photoshoot job.

    Reference photos and generated base64 are process-local; the row carries
    metadata, durable image URLs, and counters only.
    """
    images = []
    for image in job.generated_images:
        if isinstance(image, dict):
            images.append({key: value for key, value in image.items() if key != "image_base64"})
    target_status = status or job.status
    return {
        "id": job.job_id,
        "user_id": job.user_id,
        "status": target_status.value,
        "session_id": job.session_id,
        "use_case": job.use_case,
        "custom_prompt": job.custom_prompt,
        "num_images": job.num_images,
        "batch_size": job.batch_size,
        "aspect_ratio": job.aspect_ratio,
        "total_batches": job.total_batches,
        "current_batch": job.current_batch,
        "generated_images": images,
        "failed_indices": sorted(job.failed_indices),
        # Bounded per-index provider error detail (one entry per requested
        # slot), so a recovered job can still surface WHY images failed.
        "image_failures": [
            {"index": index, "error": error}
            for index, error in sorted(job.image_failures.items())
        ],
        "usage": job.usage,
        "error_message": error_message if error_message is not None else job.error_message,
        "reference_photo_count": len(job.photos),
        "created_at": job.created_at.isoformat(),
        "completed_at": utcnow_iso() if target_status in _TERMINAL_STATUSES else None,
    }


def _first_image_error(job: Optional["PhotoshootJob"]) -> Optional[str]:
    """The first (lowest-index) NON-EMPTY retained per-image failure detail.

    Lock-free on purpose so both readers can share one policy: ``get_first_error``
    takes ``cls._lock`` itself, while ``get_status`` already holds it. Two inline
    copies meant ``/status.first_error`` could disagree with the ``job_failed``
    payload the moment the policy changed.
    """
    if not job or not job.image_failures:
        return None
    return next(
        (job.image_failures[i] for i in sorted(job.image_failures) if job.image_failures[i]),
        None,
    )


def _hydrate_image_failures(row: Dict[str, Any]) -> Dict[int, str]:
    """Rebuild the per-index failure map from a persisted job row.

    Falls back to the legacy ``failed_indices`` column (with empty error strings)
    when ``image_failures`` is absent: rows written before migration 035 carry only
    the index list, and a job that spans that deploy must not lose its failure
    count. The row keeps both columns for wire compatibility; in memory only the
    map exists (see ``PhotoshootJob.image_failures``).
    """
    failures = {
        int(entry["index"]): str(entry["error"])
        for entry in row.get("image_failures") or []
        if isinstance(entry, dict) and "index" in entry
    }
    if not failures:
        failures = {int(index): "" for index in row.get("failed_indices") or []}
    return failures


_store = JobPersistenceStore(
    table="photoshoot_jobs",
    terminal_statuses=_TERMINAL_STATUSES,
    build_payload=_build_persisted_payload,
    cancelled_member=PhotoshootJobStatus.CANCELLED,
    logger=logger,
)


@dataclass
class PhotoshootJob:
    """In-memory representation of a photoshoot generation job."""
    job_id: str
    user_id: str
    status: PhotoshootJobStatus
    created_at: datetime

    # Configuration
    photos: List[str]  # base64 reference photos
    use_case: str
    custom_prompt: Optional[str] = None
    num_images: int = 10
    batch_size: int = 10
    aspect_ratio: str = "1:1"

    # Progress tracking
    session_id: str = ""
    total_batches: int = 1
    current_batch: int = 0
    generated_images: List[Dict[str, Any]] = field(default_factory=list)
    # Per-index provider error detail, retained so the job_failed payload and
    # /status can tell the client (and the operator) exactly why each slot
    # failed. Bounded: one entry per requested slot. This is the SINGLE record of
    # which slots failed — `failed_indices` below is derived from its keys, not
    # stored alongside it, because `mark_image_failed` is the only writer of
    # either and two independently-rehydrated copies could report a
    # `failed_count` that disagrees with the per-index detail in the same payload.
    image_failures: Dict[int, str] = field(default_factory=dict)

    # Cancellation
    cancelled: bool = False
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)

    # SSE subscribers
    subscribers: List[asyncio.Queue] = field(default_factory=list)

    # Event history for replay on late subscriber connect
    event_history: List[Dict[str, Any]] = field(default_factory=list)
    next_event_id: int = 1
    # Event ID of the terminal update. Event history is released after a job
    # finishes, so retain this scalar for Last-Event-ID reconnects.
    terminal_event_id: int | None = None

    # Error info
    error_message: Optional[str] = None
    usage: Optional[Dict[str, Any]] = None
    persistence_db: Any = field(default=None, repr=False, compare=False)
    recovered_from_persistence: bool = field(default=False, repr=False, compare=False)
    # Coalesced persistence state owned by JobPersistenceStore: `persistence_dirty`
    # means an in-memory mutation has not reached the durable row yet, and
    # `_persisted_status` is the status the row currently holds (the CAS anchor).
    persistence_dirty: bool = field(default=False, repr=False, compare=False)
    persistence_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False, compare=False)
    _persisted_status: Any = field(default=None, repr=False, compare=False)

    def is_cancelled(self) -> bool:
        """Check if job is cancelled."""
        return self.cancelled or self.cancel_event.is_set()

    @property
    def generated_count(self) -> int:
        return len(self.generated_images)

    @property
    def failed_indices(self) -> Set[int]:
        """Slots that failed — derived from ``image_failures``.

        An error string may be empty (a provider that failed without a message),
        but the KEY is always present, so the two are exactly equivalent.
        """
        return set(self.image_failures)

    @property
    def failed_count(self) -> int:
        return len(self.image_failures)


class PhotoshootJobService(InMemoryJobService):
    """Manages photoshoot generation jobs."""

    kind = "photoshoot"
    max_concurrent = MAX_CONCURRENT_PHOTOSHOOT_JOBS
    _store = _store
    _cancelled = PhotoshootJobStatus.CANCELLED
    _failed = PhotoshootJobStatus.FAILED
    interrupted_message = (
        "This photoshoot was interrupted by a server restart and cannot resume. "
        "Please start a new one."
    )
    _jobs: Dict[str, PhotoshootJob] = {}
    _lock: asyncio.Lock = asyncio.Lock()
    _cleanup_task: Optional[asyncio.Task] = None

    @classmethod
    def _hydrate(cls, row: Dict[str, Any], db: Any) -> Optional[PhotoshootJob]:
        try:
            status = PhotoshootJobStatus(row.get("status", PhotoshootJobStatus.PENDING.value))
            generated_images = []
            for image in row.get("generated_images") or []:
                if isinstance(image, dict):
                    generated_images.append({key: value for key, value in image.items() if key != "image_base64"})
            job = PhotoshootJob(
                job_id=str(row["id"]),
                user_id=str(row["user_id"]),
                status=status,
                created_at=_store.parse_created_at(row.get("created_at")),
                photos=[],
                use_case=str(row.get("use_case") or "aesthetic"),
                custom_prompt=row.get("custom_prompt"),
                num_images=int(row.get("num_images") or 0),
                batch_size=int(row.get("batch_size") or 1),
                aspect_ratio=str(row.get("aspect_ratio") or "1:1"),
                session_id=str(row.get("session_id") or ""),
                total_batches=int(row.get("total_batches") or 1),
                current_batch=int(row.get("current_batch") or 0),
                generated_images=generated_images,
                image_failures=_hydrate_image_failures(row),
                error_message=row.get("error_message"),
                usage=row.get("usage"),
                persistence_db=db,
                recovered_from_persistence=True,
                _persisted_status=status,
            )
            return job
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("Could not hydrate persisted photoshoot job", extra={"error": str(exc)})
            return None

    @classmethod
    async def create_job(
        cls,
        user_id: str,
        photos: List[str],
        use_case: str,
        num_images: int,
        batch_size: int = 10,
        aspect_ratio: str = "1:1",
        custom_prompt: Optional[str] = None,
        db: Any = None,
    ) -> PhotoshootJob:
        """Create a new photoshoot job.

        Raises:
            RateLimitError: If process-wide concurrent photoshoot cap is hit.
        """
        job_id = str(uuid4())
        session_id = f"ps_{uuid4().hex[:12]}"
        total_batches = max(1, (num_images + batch_size - 1) // batch_size)

        job = PhotoshootJob(
            job_id=job_id,
            user_id=user_id,
            status=PhotoshootJobStatus.PENDING,
            created_at=utcnow(),
            photos=photos,
            use_case=use_case,
            custom_prompt=custom_prompt,
            num_images=num_images,
            batch_size=batch_size,
            aspect_ratio=aspect_ratio,
            session_id=session_id,
            total_batches=total_batches,
            persistence_db=db,
        )

        await cls._admit(job, num_images=num_images, payload_mb=estimate_base64_mb(photos))
        return job

    @classmethod
    def _drop_inputs(cls, job: PhotoshootJob) -> None:
        job.photos = []

    @classmethod
    def _drop_outputs(cls, job: PhotoshootJob, *, durable_only: bool) -> None:
        for image in job.generated_images:
            if isinstance(image, dict) and (image.get("image_url") or not durable_only):
                image.pop("image_base64", None)

    @classmethod
    async def get_job_by_id(cls, job_id: str) -> Optional[PhotoshootJob]:
        """Get a job by ID without user validation (for internal use)."""
        async with cls._lock:
            return cls._jobs.get(job_id)

    @classmethod
    async def update_current_batch(cls, job_id: str, batch_num: int) -> None:
        """Update the current batch number."""
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and job.status not in _TERMINAL_STATUSES:
                job.current_batch = batch_num
                _store.mark_dirty(job)

    @classmethod
    async def add_generated_image(
        cls,
        job_id: str,
        image_id: str,
        index: int,
        image_base64: Optional[str] = None,
        image_url: Optional[str] = None,
    ) -> None:
        """Add a successfully generated image to the job."""
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and job.status not in _TERMINAL_STATUSES:
                job.generated_images.append({
                    "id": image_id,
                    "index": index,
                    "image_base64": image_base64,
                    "image_url": image_url,
                })
                _store.mark_dirty(job)

    @classmethod
    async def mark_image_failed(cls, job_id: str, index: int, error: str) -> None:
        """Mark an image generation as failed, retaining the error detail.

        The error text is bounded (500 chars) so a provider stack trace can
        never inflate the durable row; the first (lowest-index) entry is
        surfaced on the job_failed payload and /status.
        """
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and job.status not in _TERMINAL_STATUSES:
                job.image_failures[index] = (error or "")[:500]
                _store.mark_dirty(job)

    @classmethod
    async def get_first_error(cls, job_id: str) -> Optional[str]:
        """Return the first (lowest-index) retained per-image failure detail."""
        async with cls._lock:
            return _first_image_error(cls._jobs.get(job_id))

    @classmethod
    async def set_usage(cls, job_id: str, usage: Dict[str, Any]) -> None:
        """Set usage info on job completion."""
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and job.status not in _TERMINAL_STATUSES:
                job.usage = usage
                _store.mark_dirty(job)

    @classmethod
    async def get_terminal_event_id(cls, job_id: str) -> int | None:
        """Return a stable terminal SSE ID for the current worker epoch.

        Finished jobs free their replay history to release image payloads. A
        recovered terminal row therefore has no historic event ID. It cannot
        safely compare a new in-memory id with a client's id from a prior
        worker, so return ``None`` and let the events route resend an unnumbered
        terminal state. Clients can safely process that idempotent payload more
        than once; suppressing it could leave them waiting forever.
        """
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if not job or job.status not in _TERMINAL_STATUSES:
                return None
            if job.recovered_from_persistence:
                return None
            if job.terminal_event_id is None:
                job.terminal_event_id = job.next_event_id
                job.next_event_id += 1
            return job.terminal_event_id

    @classmethod
    async def get_job_status(cls, job_id: str) -> Optional[Dict[str, Any]]:
        """Get current status of a job for reconnection/polling.

        Callers resolve the job first via ``get_job`` (which handles durable
        recovery); this only reads in-memory state. Durable progress is
        coalesced on the cleanup tick and terminal transitions, so a status
        poll never triggers a full-row write.
        """
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if not job:
                return None

            return {
                "job_id": job.job_id,
                "status": job.status.value,
                "generated_count": job.generated_count,
                "failed_count": job.failed_count,
                "failed_indices": sorted(job.failed_indices),
                "partial_success": job.failed_count > 0,
                "total_count": job.num_images,
                "current_batch": job.current_batch,
                "total_batches": job.total_batches,
                "images": job.generated_images,
                "usage": job.usage,
                "error": job.error_message,
                # First per-image failure detail (provider status/message) so
                # a polled client can tell the user WHY images failed. Same
                # selection policy as get_first_error — called directly rather
                # than through it because this reader already holds cls._lock.
                "first_error": _first_image_error(job),
            }
