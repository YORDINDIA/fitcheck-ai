"""
Batch Job Service.

Manages in-memory batch processing jobs for multi-image AI extraction.
Jobs are stored in process memory and auto-expire quickly to limit OOM risk
on single-worker Railway deploys (base64 images are large).
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Set
from uuid import uuid4

from app.core.logging_config import get_context_logger
from app.services.in_memory_job_service import InMemoryJobService
from app.services.job_persistence import JobPersistenceStore
from app.utils.datetime_util import utcnow, utcnow_iso
from app.utils.db import execute_with_reconnect
from app.utils.process_metrics import estimate_base64_mb

logger = get_context_logger(__name__)

# Process-wide cap: multiple concurrent batches with large base64 payloads
# are the top OOM driver for this service.
MAX_CONCURRENT_BATCH_JOBS = 2


class BatchJobStatus(str, Enum):
    """Status of a batch processing job."""
    PENDING = "pending"
    EXTRACTING = "extracting"
    GENERATING = "generating"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


# Terminal statuses are final: a late status write from a pipeline phase that
# is still unwinding (e.g. a consumer flipping to GENERATING after the user
# cancelled) must not overwrite them.
_TERMINAL_STATUSES = frozenset({
    BatchJobStatus.COMPLETED,
    BatchJobStatus.CANCELLED,
    BatchJobStatus.FAILED,
})


def _build_persisted_payload(
    job: "BatchJob",
    *,
    status: Optional[BatchJobStatus] = None,
    error_message: Optional[str] = None,
) -> Dict[str, Any]:
    """Durable summary row for a batch job.

    Persists metadata and durable storage URLs only. Base64 input/output is
    intentionally process-local to avoid turning Supabase into a large-payload
    job queue.
    """
    images = [
        {
            "image_id": image.image_id,
            "filename": image.filename,
            "source_image_url": image.source_image_url,
            "source_image_storage_path": image.source_image_storage_path,
            "extraction_status": image.extraction_status.value,
            "extraction_error": image.extraction_error,
        }
        for image in job.images.values()
    ]
    items = []
    for item in job.detected_items:
        row = item.to_dict()
        row.pop("generated_image_base64", None)
        items.append(row)

    target_status = status or job.status
    return {
        "id": job.job_id,
        "user_id": job.user_id,
        "status": target_status.value,
        "job_type": "batch",
        "total_images": job.total_images,
        "total_items": job.total_items,
        "extractions_completed": len(job.extraction_completed),
        "extractions_failed": len(job.extraction_failed),
        "generations_completed": len(job.generation_completed),
        "generations_failed": len(job.generation_failed),
        "auto_generate": job.auto_generate,
        "generation_batch_size": job.generation_batch_size,
        "reserved_generations": getattr(job, "reserved_generations", 0) or 0,
        "error_message": error_message if error_message is not None else job.error_message,
        "items": items,
        "images": images,
        "created_at": job.created_at.isoformat(),
        "completed_at": utcnow_iso() if target_status in _TERMINAL_STATUSES else None,
    }


def _parse_image_extraction_status(value: Any) -> BatchJobStatus:
    """Parse a persisted per-image extraction status, defaulting to pending.

    Only the three statuses this service writes (pending/completed/failed) are
    expected; any legacy value must not abort hydration of the whole job.
    """
    try:
        return BatchJobStatus(str(value or BatchJobStatus.PENDING.value))
    except ValueError:
        return BatchJobStatus.PENDING


_store = JobPersistenceStore(
    table="extraction_jobs",
    terminal_statuses=_TERMINAL_STATUSES,
    build_payload=_build_persisted_payload,
    cancelled_member=BatchJobStatus.CANCELLED,
    # Zeroed by release_job_generation_quota; writing it again would let the
    # same reservation be released twice.
    create_only=frozenset({"reserved_generations"}),
    logger=logger,
)


@dataclass
class BatchImageData:
    """Data for a single image in a batch job."""
    image_id: str
    image_base64: str
    filename: Optional[str] = None
    # Persisted source photo (object-storage URL + path). Set once before
    # extraction runs so every item detected in this photo can carry the same
    # reference for product-image generation. The in-memory base64 is dropped
    # after extraction (release_inputs); the URL survives.
    source_image_url: Optional[str] = None
    source_image_storage_path: Optional[str] = None
    extraction_status: BatchJobStatus = BatchJobStatus.PENDING
    extraction_error: Optional[str] = None


@dataclass
class DetectedItemData:
    """A detected item from extraction."""
    temp_id: str
    image_id: str  # Source image
    category: str
    sub_category: Optional[str] = None
    colors: List[str] = field(default_factory=list)
    material: Optional[str] = None
    pattern: Optional[str] = None
    brand: Optional[str] = None
    confidence: float = 0.0
    bounding_box: Optional[Dict[str, float]] = None
    detailed_description: Optional[str] = None
    person_id: Optional[str] = None
    person_label: Optional[str] = None
    is_current_user_person: bool = False
    include_in_wardrobe: bool = True
    status: str = "detected"
    # Original source photo reference. Copied from BatchImageData at add time
    # so the generation phase can fetch it back as the reference image without
    # needing the in-memory bytes (which are released after extraction).
    source_image_url: Optional[str] = None
    source_image_storage_path: Optional[str] = None
    generated_image_base64: Optional[str] = None
    generated_image_url: Optional[str] = None
    # Durable bucket key of the generated studio photo (``tmp/{user}/batch/...``
    # at generation time). Surfaced alongside ``generated_image_url`` so the
    # save flow can persist a re-materializable key instead of the short-lived
    # presigned URL — the web batch save previously stored the URL with a NULL
    # ``storage_path`` and the read path could never re-mint it (2026-08-09
    # closet-image RCA follow-up).
    generated_image_storage_path: Optional[str] = None
    generation_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "temp_id": self.temp_id,
            "image_id": self.image_id,
            "category": self.category,
            "sub_category": self.sub_category,
            "colors": self.colors,
            "material": self.material,
            "pattern": self.pattern,
            "brand": self.brand,
            "confidence": self.confidence,
            "bounding_box": self.bounding_box,
            "detailed_description": self.detailed_description,
            "person_id": self.person_id,
            "person_label": self.person_label,
            "is_current_user_person": self.is_current_user_person,
            "include_in_wardrobe": self.include_in_wardrobe,
            "status": self.status,
            "source_image_url": self.source_image_url,
            "source_image_storage_path": self.source_image_storage_path,
            "generated_image_base64": self.generated_image_base64,
            "generated_image_url": self.generated_image_url,
            "generated_image_storage_path": self.generated_image_storage_path,
            "generation_error": self.generation_error,
        }


@dataclass
class BatchJob:
    """In-memory representation of a batch processing job."""
    job_id: str
    user_id: str
    status: BatchJobStatus
    created_at: datetime
    auto_generate: bool = True
    generation_batch_size: int = 30

    # Images and items
    images: Dict[str, BatchImageData] = field(default_factory=dict)
    detected_items: List[DetectedItemData] = field(default_factory=list)

    # Progress tracking
    extraction_completed: Set[str] = field(default_factory=set)
    extraction_failed: Dict[str, str] = field(default_factory=dict)  # image_id -> error
    generation_completed: Set[str] = field(default_factory=set)
    generation_failed: Dict[str, str] = field(default_factory=dict)  # temp_id -> error

    # Cancellation
    cancelled: bool = False
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)

    # SSE subscribers (queues for sending events)
    subscribers: List[asyncio.Queue] = field(default_factory=list)
    event_history: List[Dict[str, Any]] = field(default_factory=list)
    next_event_id: int = 1
    terminal_event_id: Optional[int] = None

    # Error info
    error_message: Optional[str] = None
    # Persistence is injectable so existing unit tests and non-API callers can
    # continue using the in-memory service. API-created jobs attach the hosted
    # Supabase client here; raw image payloads are never serialized to DB.
    persistence_db: Any = field(default=None, repr=False, compare=False)
    recovered_from_persistence: bool = field(default=False, repr=False, compare=False)
    # Coalesced persistence state owned by JobPersistenceStore: `persistence_dirty`
    # means an in-memory mutation has not reached the durable row yet, and
    # `_persisted_status` is the status the row currently holds (the CAS anchor).
    persistence_dirty: bool = field(default=False, repr=False, compare=False)
    persistence_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False, compare=False)
    _persisted_status: Any = field(default=None, repr=False, compare=False)
    # Daily GENERATION quota reserved at admission (total_images * 3 when
    # auto_generate). The pipeline releases the unused remainder at the
    # terminal transition (A2-02); see release_unused_generation_quota.
    # Written to the row once, at creation; the release RPC zeroes it there.
    reserved_generations: int = 0

    def is_cancelled(self) -> bool:
        """Check if job is cancelled."""
        return self.cancelled or self.cancel_event.is_set()

    @property
    def total_images(self) -> int:
        return len(self.images)

    @property
    def total_items(self) -> int:
        return len(self.detected_items)


class BatchJobService(InMemoryJobService):
    """Manages batch processing jobs."""

    kind = "batch"
    max_concurrent = MAX_CONCURRENT_BATCH_JOBS
    _store = _store
    _cancelled = BatchJobStatus.CANCELLED
    _failed = BatchJobStatus.FAILED
    interrupted_message = (
        "This job was interrupted by a server restart and cannot resume. "
        "Please start a new batch."
    )
    _jobs: Dict[str, BatchJob] = {}
    _lock: asyncio.Lock = asyncio.Lock()
    _cleanup_task: Optional[asyncio.Task] = None

    @classmethod
    def _hydrate(cls, row: Dict[str, Any], db: Any) -> Optional[BatchJob]:
        try:
            status = BatchJobStatus(row.get("status", BatchJobStatus.PENDING.value))
            raw_images = row.get("images") or []
            if isinstance(raw_images, dict):
                raw_images = list(raw_images.values())
            images = {
                str(raw.get("image_id")): BatchImageData(
                    image_id=str(raw.get("image_id")),
                    image_base64="",
                    filename=raw.get("filename"),
                    source_image_url=raw.get("source_image_url"),
                    source_image_storage_path=raw.get("source_image_storage_path"),
                    extraction_status=_parse_image_extraction_status(raw.get("extraction_status")),
                    extraction_error=raw.get("extraction_error"),
                )
                for raw in raw_images
                if isinstance(raw, dict) and raw.get("image_id")
            }
            items: List[DetectedItemData] = []
            for raw in row.get("items") or []:
                if not isinstance(raw, dict):
                    continue
                item = DetectedItemData(
                    temp_id=str(raw.get("temp_id") or uuid4()),
                    image_id=str(raw.get("image_id") or next(iter(images), "persisted")),
                    category=str(raw.get("category") or "other"),
                    sub_category=raw.get("sub_category"),
                    colors=raw.get("colors") or [],
                    material=raw.get("material"),
                    pattern=raw.get("pattern"),
                    brand=raw.get("brand"),
                    confidence=float(raw.get("confidence") or 0),
                    bounding_box=raw.get("bounding_box"),
                    detailed_description=raw.get("detailed_description"),
                    person_id=raw.get("person_id"),
                    person_label=raw.get("person_label"),
                    is_current_user_person=bool(raw.get("is_current_user_person")),
                    include_in_wardrobe=bool(raw.get("include_in_wardrobe", True)),
                    status=str(raw.get("status") or "detected"),
                    source_image_url=raw.get("source_image_url"),
                    source_image_storage_path=raw.get("source_image_storage_path"),
                    generated_image_url=raw.get("generated_image_url"),
                    generated_image_storage_path=raw.get("generated_image_storage_path"),
                    generation_error=raw.get("generation_error"),
                )
                items.append(item)
            job = BatchJob(
                job_id=str(row["id"]),
                user_id=str(row["user_id"]),
                status=status,
                created_at=_store.parse_created_at(row.get("created_at")),
                auto_generate=bool(row.get("auto_generate", True)),
                generation_batch_size=int(row.get("generation_batch_size") or 1),
                images=images,
                detected_items=items,
                error_message=row.get("error_message"),
                persistence_db=db,
                recovered_from_persistence=True,
                _persisted_status=status,
                # Restore the admission reservation (migration 053) so a
                # restart cannot strand it: the recovered shell can then
                # release the unused remainder when it is cancelled or
                # evicted, instead of leaking the user's daily generation
                # quota forever.
                reserved_generations=int(row.get("reserved_generations") or 0),
            )
            job.extraction_completed = {
                image_id for image_id, image in images.items()
                if image.extraction_status == BatchJobStatus.COMPLETED
            }
            job.extraction_failed = {
                image_id: image.extraction_error or "Extraction failed"
                for image_id, image in images.items()
                if image.extraction_status == BatchJobStatus.FAILED
            }
            job.generation_completed = {item.temp_id for item in items if item.generated_image_url or item.status == "generated"}
            job.generation_failed = {
                item.temp_id: item.generation_error or "Generation failed"
                for item in items
                if item.generation_error or item.status == "failed"
            }
            return job
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("Could not hydrate persisted batch job", extra={"error": str(exc)})
            return None

    @classmethod
    async def create_job(
        cls,
        user_id: str,
        images: List[Dict[str, Any]],
        auto_generate: bool = True,
        generation_batch_size: int = 30,
        db: Any = None,
        reserved_generations: int = 0,
    ) -> BatchJob:
        """Create a new batch job.

        ``reserved_generations`` is the daily GENERATION quota reserved at
        admission (total_images x 3). It is persisted with the durable row
        (migration 053) so a process restart can restore and reconcile it;
        without persistence the recovered shell carried 0 and the unused
        reservation was never released (A3-xx).

        Raises:
            RateLimitError: If process-wide concurrent batch job cap is hit.
        """
        # Fail fast: do not build large base64 structures on a full server.
        # _admit checks again when it takes the slot.
        cls._require_capacity()

        job_id = str(uuid4())

        # Convert images to BatchImageData
        image_dict = {}
        payload_sizes: List[str] = []
        for img in images:
            b64 = img["image_base64"]
            payload_sizes.append(b64)
            image_data = BatchImageData(
                image_id=img["image_id"],
                image_base64=b64,
                filename=img.get("filename"),
                source_image_url=img.get("source_image_url"),
                source_image_storage_path=img.get("source_image_storage_path"),
            )
            image_dict[img["image_id"]] = image_data

        job = BatchJob(
            job_id=job_id,
            user_id=user_id,
            status=BatchJobStatus.PENDING,
            created_at=utcnow(),
            auto_generate=auto_generate,
            generation_batch_size=generation_batch_size,
            images=image_dict,
            persistence_db=db,
            reserved_generations=reserved_generations,
        )

        await cls._admit(
            job,
            image_count=len(images),
            payload_mb=estimate_base64_mb(payload_sizes),
        )
        return job

    @classmethod
    def _drop_inputs(cls, job: BatchJob) -> None:
        for image in job.images.values():
            image.image_base64 = ""

    @classmethod
    def _drop_outputs(cls, job: BatchJob, *, durable_only: bool) -> None:
        for item in job.detected_items:
            if item.generated_image_url or not durable_only:
                item.generated_image_base64 = None

    @classmethod
    async def _settle(cls, job: BatchJob) -> bool:
        # A job that ended never generates its remaining items: hand back the
        # generation quota reserved at admission but not consumed (A2-02).
        await cls.release_unused_generation_quota(job)
        return job.persistence_db is None or not job.reserved_generations

    @classmethod
    async def release_single_image_payload(cls, job_id: str, image_id: str) -> None:
        """Drop ONE image's source base64 once its extraction has finished.

        Runs per-image as extractions complete (see
        batch_extraction_service._extract_single_image) so early-finishing
        images of a large batch do not pin tens of MB while later images are
        still extracting. `release_inputs` remains the phase-end
        backstop for cancelled/never-started images.
        """
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and image_id in job.images:
                job.images[image_id].image_base64 = ""

    @classmethod
    async def release_unused_generation_quota(cls, job: "BatchJob", db: Any = None) -> None:
        """Return daily GENERATION quota reserved at admission but never consumed.

        Admission reserves ``total_images * 3`` generation slots up front (the
        per-photo item estimate, see batch_processing._check_batch_rate_limits)
        and the old code only released them on admission-failure paths, so a
        batch that generated fewer images than reserved (fewer items detected,
        extraction failures, cancellation) burned the difference from the
        user's daily quota forever (A2-02).

        The claim + release is ONE atomic database operation
        (``release_job_generation_quota``, migration 055) keyed by job id.
        The unused count is derived on the database from the durable job
        row (reserved minus items that actually generated) so a worker
        with a stale in-memory ``generation_completed`` set cannot
        over/under-refund. Best-effort: a failing release RPC must never
        fail the pipeline or cancel path.
        """
        async with job.persistence_lock:
            await cls._release_unused_generation_quota(job, db)

    @classmethod
    async def _release_unused_generation_quota(cls, job: "BatchJob", db: Any) -> None:
        reserved = job.reserved_generations
        if reserved <= 0:
            return
        # The RPC counts what was generated from the durable row. While that row
        # is behind memory it would refund images the user did receive. With the
        # lock held, a job that has ended and is not dirty has a current row.
        if job.persistence_db is not None:
            try:
                await _store.flush_locked(job)
            except Exception as exc:
                logger.warning(
                    "Could not write the job row; keeping the generation reservation",
                    job_id=job.job_id,
                    error_type=type(exc).__name__,
                )
                return
            if job.persistence_dirty or job.status not in _TERMINAL_STATUSES:
                return
        actually_generated = len(job.generation_completed)
        unused = max(0, reserved - actually_generated)
        db_client = db or job.persistence_db
        if db_client is None:
            logger.warning(
                "Cannot release unused generation quota: no db client",
                extra={"job_id": job.job_id, "user_id": job.user_id, "unused": unused},
            )
            return
        try:
            await execute_with_reconnect(
                lambda d: d.rpc(
                    "release_job_generation_quota",
                    {
                        "p_job_id": job.job_id,
                        "p_user_id": job.user_id,
                        "p_count": unused,
                    },
                ).execute(),
                db_client,
                extra={
                    "operation": "release_job_generation_quota",
                    "job_id": job.job_id,
                    "user_id": job.user_id,
                    "unused": unused,
                },
            )
        except Exception as exc:
            # The reservation is intentionally KEPT: the in-memory value still
            # reflects it, so the next cleanup tick retries the
            # release. No blind durable restore here — that was the source of
            # a possible double release after a lost RPC response (migration
            # 055 makes the retry idempotent instead).
            logger.warning(
                "Failed to release unused generation quota; keeping the "
                "reservation so the next cleanup tick retries",
                extra={
                    "job_id": job.job_id,
                    "user_id": job.user_id,
                    "unused": unused,
                    "reserved": reserved,
                    "error": str(exc),
                },
            )
            return
        # The RPC either won the claim (reservation zeroed + quota released)
        # or returned FALSE (another caller already released it). Either way
        # the durable reservation is gone.
        job.reserved_generations = 0

    @classmethod
    async def check_durable_cancel(cls, job: BatchJob) -> None:
        """Adopt a CANCELLED status a non-owner worker persisted for this job.

        Cancellation is a cross-process signal: a worker that only hydrates
        the durable row (``cancel_job`` on a non-owner) can persist CANCELLED
        but cannot set the owner's in-memory ``cancel_event``. Pipeline
        checkpoints call this so a cancelled job stops promptly instead of
        grinding through queued extraction/generation until its next flush.
        """
        async with job.persistence_lock:
            if job.persistence_db is None or job.status in _TERMINAL_STATUSES:
                return
            if job.cancelled or job.cancel_event.is_set():
                return
            try:
                db_status = await _store._read_status(job)
            except Exception as exc:
                # Only a hint; the terminal write reconciles for real.
                logger.warning(
                    "Could not check for a durable cancel",
                    job_id=job.job_id,
                    error_type=type(exc).__name__,
                )
                return
            if db_status == BatchJobStatus.CANCELLED.value:
                _store._adopt_external_terminal(job, db_status)

    @classmethod
    async def add_detected_items(
        cls, job_id: str, image_id: str, items: List[Dict[str, Any]]
    ) -> List[DetectedItemData]:
        """Add detected items from an image. Returns the created item rows."""
        added: List[DetectedItemData] = []
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and job.status not in _TERMINAL_STATUSES:
                # Items inherit the source photo's persisted URL so the
                # generation phase can re-fetch it as a reference image even
                # after the in-memory base64 has been released.
                image_data = job.images.get(image_id)
                source_url = image_data.source_image_url if image_data else None
                source_path = (
                    image_data.source_image_storage_path if image_data else None
                )
                for item in items:
                    item_data = DetectedItemData(
                        temp_id=item.get("temp_id", str(uuid4())),
                        image_id=image_id,
                        category=item.get("category", "other"),
                        sub_category=item.get("sub_category"),
                        colors=item.get("colors", []),
                        material=item.get("material"),
                        pattern=item.get("pattern"),
                        brand=item.get("brand"),
                        confidence=item.get("confidence", 0.5),
                        bounding_box=item.get("bounding_box"),
                        detailed_description=item.get("detailed_description"),
                        person_id=item.get("person_id"),
                        person_label=item.get("person_label"),
                        is_current_user_person=bool(item.get("is_current_user_person", False)),
                        include_in_wardrobe=bool(item.get("include_in_wardrobe", True)),
                        status="detected",
                        source_image_url=item.get("source_image_url") or source_url,
                        source_image_storage_path=item.get("source_image_storage_path") or source_path,
                    )
                    job.detected_items.append(item_data)
                    added.append(item_data)
                job.extraction_completed.add(image_id)
                if image_id in job.images:
                    job.images[image_id].extraction_status = BatchJobStatus.COMPLETED
                    job.images[image_id].extraction_error = None
                _store.mark_dirty(job)
        return added

    @classmethod
    async def mark_extraction_failed(cls, job_id: str, image_id: str, error: str) -> None:
        """Mark an image extraction as failed."""
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and job.status not in _TERMINAL_STATUSES:
                job.extraction_failed[image_id] = error
                if image_id in job.images:
                    job.images[image_id].extraction_status = BatchJobStatus.FAILED
                    job.images[image_id].extraction_error = error
                _store.mark_dirty(job)

    @classmethod
    async def restore_cached_items(cls, job_id: str, items: List[Dict[str, Any]]) -> None:
        """
        Restore detected items from a cached single-image extraction result.

        This hydrates a newly created in-memory job so SSE/status consumers can
        read cached items through the normal batch job interfaces.
        """
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if not job:
                return

            default_image_id = next(iter(job.images.keys()), "cached_image")
            restored_items: List[DetectedItemData] = []

            for raw in items:
                if not isinstance(raw, dict):
                    continue

                raw_colors = raw.get("colors")
                colors = [str(color) for color in raw_colors] if isinstance(raw_colors, list) else []

                confidence_raw = raw.get("confidence")
                try:
                    confidence = float(confidence_raw) if confidence_raw is not None else 0.0
                except (TypeError, ValueError):
                    confidence = 0.0

                include_raw = raw.get("include_in_wardrobe")
                include_in_wardrobe = include_raw if isinstance(include_raw, bool) else True

                restored_items.append(
                    DetectedItemData(
                        temp_id=str(raw.get("temp_id") or uuid4()),
                        image_id=str(raw.get("image_id") or default_image_id),
                        category=str(raw.get("category") or "other"),
                        sub_category=raw.get("sub_category"),
                        colors=colors,
                        material=raw.get("material"),
                        pattern=raw.get("pattern"),
                        brand=raw.get("brand"),
                        confidence=confidence,
                        bounding_box=raw.get("bounding_box"),
                        detailed_description=raw.get("detailed_description"),
                        person_id=raw.get("person_id"),
                        person_label=raw.get("person_label"),
                        is_current_user_person=bool(raw.get("is_current_user_person", False)),
                        include_in_wardrobe=include_in_wardrobe,
                        status=str(raw.get("status") or "detected"),
                        source_image_url=raw.get("source_image_url"),
                        source_image_storage_path=raw.get("source_image_storage_path"),
                        generated_image_base64=raw.get("generated_image_base64"),
                        generated_image_url=raw.get("generated_image_url"),
                        generated_image_storage_path=raw.get("generated_image_storage_path"),
                        generation_error=raw.get("generation_error"),
                    )
                )

            job.detected_items = restored_items
            job.extraction_completed = set(job.images.keys())
            job.extraction_failed = {}
            for image in job.images.values():
                image.extraction_status = BatchJobStatus.COMPLETED
                image.extraction_error = None
            job.generation_completed = set()
            job.generation_failed = {}

            for item in job.detected_items:
                has_generated_image = bool(item.generated_image_base64) or bool(item.generated_image_url)
                if item.status == "generated" or has_generated_image:
                    job.generation_completed.add(item.temp_id)
                elif item.status == "failed" or item.generation_error:
                    job.generation_failed[item.temp_id] = item.generation_error or "Generation failed"

            _store.mark_dirty(job)

    @classmethod
    async def update_item_generation(
        cls,
        job_id: str,
        temp_id: str,
        generated_image_base64: Optional[str] = None,
        generated_image_url: Optional[str] = None,
        generated_image_storage_path: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """Update item with generation result."""
        async with cls._lock:
            job = cls._jobs.get(job_id)
            if job and job.status not in _TERMINAL_STATUSES:
                for item in job.detected_items:
                    if item.temp_id == temp_id:
                        if error:
                            item.status = "failed"
                            item.generation_error = error
                            job.generation_failed[temp_id] = error
                        else:
                            item.status = "generated"
                            item.generated_image_base64 = generated_image_base64
                            item.generated_image_url = generated_image_url
                            item.generated_image_storage_path = generated_image_storage_path
                            job.generation_completed.add(temp_id)
                        _store.mark_dirty(job)
                        break

    @classmethod
    async def get_job_status(cls, job_id: str) -> Optional[Dict[str, Any]]:
        """Get current status of a job for reconnection.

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
                "total_images": job.total_images,
                "extractions_completed": len(job.extraction_completed),
                "extractions_failed": len(job.extraction_failed),
                "total_items": job.total_items,
                "generations_completed": len(job.generation_completed),
                "generations_failed": len(job.generation_failed),
                "items": [item.to_dict() for item in job.detected_items],
                "error": job.error_message,
            }
