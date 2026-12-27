"""
Persistence layer for social import jobs.
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter

from datetime import datetime

from app.utils.datetime_util import parse_utc_datetime, utcnow, utcnow_iso
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from app.models.social_import import (
    SocialImportItemStatus,
    SocialImportJobStatus,
    SocialImportPhotoStatus,
)

logger = logging.getLogger(__name__)

# A4-08: bounded event ledger. Every event row carries a full photo payload,
# so an unbounded ledger grows without limit and a reconnect replays the whole
# history. Keep only the newest EVENTS_PER_JOB_MAX rows per job (trimmed on
# insert) and cap every replay read to the same window.
EVENTS_PER_JOB_MAX = 200
REPLAY_EVENTS_MAX = 200

# Hosted PostgREST returns at most this many rows per response.
_PAGE_SIZE = 1000

# Statuses a job never leaves. Writes that must not overwrite a finished job
# (for example cancel) pass this as exclude_statuses.
TERMINAL_JOB_STATUSES = (
    SocialImportJobStatus.COMPLETED,
    SocialImportJobStatus.CANCELLED,
    SocialImportJobStatus.FAILED,
)

_REVIEWABLE = (
    SocialImportPhotoStatus.AWAITING_REVIEW.value,
    SocialImportPhotoStatus.BUFFERED_READY.value,
)
_UNPROCESSED = (
    SocialImportPhotoStatus.QUEUED.value,
    SocialImportPhotoStatus.PROCESSING.value,
)

# Photo metadata: when an approval began to save its items. Other instances do
# not share the job lock, so this tells them to leave the images alone. Only the
# approval that wrote a mark takes it off; the time is precise enough to tell.
SAVING_SINCE_KEY = "saving_since"
# An older mark was left by an approval that died.
SAVING_TIMEOUT_SECONDS = 600


def is_being_saved(photo: Dict[str, Any]) -> bool:
    since = parse_utc_datetime((photo.get("metadata") or {}).get(SAVING_SINCE_KEY))
    return (
        since is not None
        and (utcnow() - since).total_seconds() < SAVING_TIMEOUT_SECONDS
    )


def _utc_now_iso() -> str:
    return utcnow_iso()


async def _fetch_all(query: Callable[[], Any]) -> List[Dict[str, Any]]:
    """Every row of ``query``, a page at a time, in the order of the ids."""
    rows: List[Dict[str, Any]] = []
    while True:
        page = await asyncio.to_thread(
            query().order("id").range(len(rows), len(rows) + _PAGE_SIZE - 1).execute
        )
        rows.extend(page.data or [])
        if len(page.data or []) < _PAGE_SIZE:
            return rows


class SocialImportJobStore:
    """Database operations for social import resources."""

    @staticmethod
    async def create_job(
        db,
        *,
        user_id: str,
        platform: str,
        source_url: str,
        normalized_url: str,
        max_concurrent_jobs: int = 1,
    ) -> Dict[str, Any]:
        """Create a job under the database-enforced per-user limit."""
        result = await asyncio.to_thread(
            db.rpc(
                "create_social_import_job",
                {
                    "p_user_id": user_id,
                    "p_platform": platform,
                    "p_source_url": source_url,
                    "p_normalized_url": normalized_url,
                    "p_max_concurrent_jobs": max_concurrent_jobs,
                },
            ).execute
        )
        rows = result.data or []
        if not rows:
            raise RuntimeError("Failed to create social import job")
        return rows[0]

    @staticmethod
    async def get_job(db, *, job_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        result = await asyncio.to_thread(
            db.table("social_import_jobs")
            .select("*")
            .eq("id", job_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute
        )
        rows = result.data or []
        return rows[0] if rows else None

    @staticmethod
    async def count_active_jobs(db, *, user_id: str) -> int:
        terminal_statuses = [s.value for s in TERMINAL_JOB_STATUSES]
        result = await asyncio.to_thread(
            db.table("social_import_jobs")
            .select("id")
            .eq("user_id", user_id)
            .not_.in_("status", terminal_statuses)
            .execute
        )
        return len(result.data or [])

    @staticmethod
    async def update_job(
        db,
        *,
        job_id: str,
        user_id: str,
        updates: Dict[str, Any],
        exclude_statuses: Optional[Iterable[SocialImportJobStatus]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Update one job row. When exclude_statuses is given, the row is only
        updated if its current status is not in that set; otherwise None."""
        payload = dict(updates)
        payload["updated_at"] = _utc_now_iso()
        query = (
            db.table("social_import_jobs")
            .update(payload)
            .eq("id", job_id)
            .eq("user_id", user_id)
        )
        if exclude_statuses:
            query = query.not_.in_("status", [s.value for s in exclude_statuses])
        result = await asyncio.to_thread(query.execute)
        rows = result.data or []
        return rows[0] if rows else None

    @classmethod
    async def set_job_status(
        cls,
        db,
        *,
        job_id: str,
        user_id: str,
        status: SocialImportJobStatus,
        error_message: Optional[str] = None,
        completed: bool = False,
        exclude_statuses: Optional[Iterable[SocialImportJobStatus]] = None,
    ) -> Optional[Dict[str, Any]]:
        updates: Dict[str, Any] = {
            "status": status.value,
            "error_message": error_message,
        }
        if completed:
            updates["completed_at"] = _utc_now_iso()
        return await cls.update_job(
            db,
            job_id=job_id,
            user_id=user_id,
            updates=updates,
            exclude_statuses=exclude_statuses,
        )

    @staticmethod
    async def add_discovered_photos(
        db,
        *,
        job_id: str,
        user_id: str,
        start_ordinal: int,
        photos: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        if not photos:
            return []

        rows: List[Dict[str, Any]] = []
        now_iso = _utc_now_iso()
        for idx, photo in enumerate(photos):
            rows.append(
                {
                    "job_id": job_id,
                    "user_id": user_id,
                    "ordinal": start_ordinal + idx,
                    "source_photo_id": photo.get("source_photo_id"),
                    "source_photo_url": photo["source_photo_url"],
                    "source_thumb_url": photo.get("source_thumb_url"),
                    "source_taken_at": photo.get("source_taken_at"),
                    "status": SocialImportPhotoStatus.QUEUED.value,
                    "metadata": photo.get("metadata") or {},
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }
            )

        # A4-06: dedupe discovered photos without replacing existing rows.
        # Pagination overlaps and discovery retries can present the same
        # source photo twice. Deleting the old row cascades into its imported
        # items, so keep the first row and insert only new source ids.
        source_ids = [row["source_photo_id"] for row in rows if row.get("source_photo_id")]
        existing_source_ids: set[str] = set()
        if source_ids:
            existing_result = await asyncio.to_thread(
                db.table("social_import_photos")
                .select("source_photo_id")
                .eq("job_id", job_id)
                .eq("user_id", user_id)
                .in_("source_photo_id", source_ids)
                .execute
            )
            existing_source_ids = {
                row.get("source_photo_id")
                for row in (existing_result.data or [])
                if row.get("source_photo_id")
            }

        seen_source_ids: set[str] = set()
        deduped_rows: List[Dict[str, Any]] = []
        for row in rows:
            source_id = row.get("source_photo_id")
            if source_id:
                if source_id in existing_source_ids or source_id in seen_source_ids:
                    continue
                seen_source_ids.add(source_id)
            deduped_rows.append(row)

        # Assign ordinals after filtering. The caller advances by the number
        # inserted, so assigning them before filtering can reuse an ordinal on
        # the next discovery page when this page overlaps a prior one.
        for idx, row in enumerate(deduped_rows):
            row["ordinal"] = start_ordinal + idx
        rows = deduped_rows

        if rows:
            result = await asyncio.to_thread(db.table("social_import_photos").insert(rows).execute)
            inserted = result.data or []
        else:
            inserted = []

        # A4-05: derive discovered_photos/total_photos from a single COUNT(*)
        # over social_import_photos instead of a read-modify-write of the job
        # row. The old two-statement pattern failed the whole job when the
        # counter update hiccuped; a counter failure must only log (the
        # counters are re-synced by _sync_job_counters on every status read).
        try:
            count_result = await asyncio.to_thread(
                db.table("social_import_photos")
                .select("id", count="exact", head=True)
                .eq("job_id", job_id)
                .eq("user_id", user_id)
                .execute
            )
            total = getattr(count_result, "count", None)
            if total is not None:
                job = await SocialImportJobStore.get_job(db, job_id=job_id, user_id=user_id)
                if job:
                    await SocialImportJobStore.update_job(
                        db,
                        job_id=job_id,
                        user_id=user_id,
                        updates={
                            "discovered_photos": total,
                            "total_photos": max(int(job.get("total_photos") or 0), total),
                        },
                    )
        except Exception as counter_err:  # noqa: BLE001 - counter failure must not fail the job
            logger.warning(
                "Failed to sync discovered-photo counters; continuing",
                extra={"job_id": job_id, "error": str(counter_err)[:300]},
            )

        return inserted

    @staticmethod
    async def get_photo(
        db,
        *,
        job_id: str,
        user_id: str,
        photo_id: str,
    ) -> Optional[Dict[str, Any]]:
        result = await asyncio.to_thread(
            db.table("social_import_photos")
            .select("*")
            .eq("id", photo_id)
            .eq("job_id", job_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute
        )
        rows = result.data or []
        return rows[0] if rows else None

    @staticmethod
    async def list_photos(
        db,
        *,
        job_id: str,
        user_id: str,
        statuses: Optional[Iterable[SocialImportPhotoStatus]] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        query = (
            db.table("social_import_photos")
            .select("*")
            .eq("job_id", job_id)
            .eq("user_id", user_id)
            .order("ordinal")
        )

        if statuses:
            status_values = [status.value for status in statuses]
            if len(status_values) == 1:
                query = query.eq("status", status_values[0])
            else:
                query = query.in_("status", status_values)

        if limit is not None:
            query = query.limit(limit)

        result = await asyncio.to_thread(query.execute)
        return result.data or []

    @staticmethod
    async def update_photo(
        db,
        *,
        job_id: str,
        user_id: str,
        photo_id: str,
        updates: Dict[str, Any],
        only_statuses: Optional[Iterable[SocialImportPhotoStatus]] = None,
        only_mark_of: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Update one photo; None when it is missing, not in ``only_statuses`` or
        its saving mark is no longer the one in the row ``only_mark_of``."""
        payload = dict(updates)
        payload["updated_at"] = _utc_now_iso()
        query = (
            db.table("social_import_photos")
            .update(payload)
            .eq("id", photo_id)
            .eq("job_id", job_id)
            .eq("user_id", user_id)
        )
        if only_statuses is not None:
            query = query.in_("status", [status.value for status in only_statuses])
        if only_mark_of is not None:
            mark = (only_mark_of.get("metadata") or {}).get(SAVING_SINCE_KEY)
            column = f"metadata->>{SAVING_SINCE_KEY}"
            query = query.eq(column, mark) if mark else query.is_(column, "null")
        result = await asyncio.to_thread(query.execute)
        rows = result.data or []
        return rows[0] if rows else None

    @staticmethod
    async def claim_next_queued_photo(
        db,
        *,
        job_id: str,
        user_id: str,
    ) -> Optional[Dict[str, Any]]:
        queued = await SocialImportJobStore.list_photos(
            db,
            job_id=job_id,
            user_id=user_id,
            statuses=[SocialImportPhotoStatus.QUEUED],
            limit=1,
        )
        if not queued:
            return None

        candidate = queued[0]
        result = await asyncio.to_thread(
            db.table("social_import_photos")
            .update(
                {
                    "status": SocialImportPhotoStatus.PROCESSING.value,
                    "processing_started_at": _utc_now_iso(),
                    "updated_at": _utc_now_iso(),
                }
            )
            .eq("id", candidate["id"])
            .eq("job_id", job_id)
            .eq("user_id", user_id)
            .eq("status", SocialImportPhotoStatus.QUEUED.value)
            .execute
        )
        rows = result.data or []
        return rows[0] if rows else None

    @staticmethod
    async def take_over_photo(
        db, *, photo: Dict[str, Any], user_id: str, started_before: datetime
    ) -> Optional[Dict[str, Any]]:
        """Claim a photo left in processing before ``started_before``, else None.

        The start time is compared in the update too, so only one taker wins.
        """
        started = photo.get("processing_started_at")
        if started and (parse_utc_datetime(started) or started_before) > started_before:
            return None
        query = (
            db.table("social_import_photos")
            .update({"processing_started_at": _utc_now_iso(), "updated_at": _utc_now_iso()})
            .eq("id", photo["id"])
            .eq("job_id", photo["job_id"])
            .eq("user_id", user_id)
            .eq("status", SocialImportPhotoStatus.PROCESSING.value)
        )
        if started:
            query = query.eq("processing_started_at", started)
        else:
            query = query.is_("processing_started_at", "null")
        result = await asyncio.to_thread(query.execute)
        rows = result.data or []
        return rows[0] if rows else None

    @staticmethod
    async def get_slots(
        db,
        *,
        job_id: str,
        user_id: str,
    ) -> Dict[str, Optional[Dict[str, Any]]]:
        rows = await SocialImportJobStore.list_photos(
            db,
            job_id=job_id,
            user_id=user_id,
            statuses=[
                SocialImportPhotoStatus.AWAITING_REVIEW,
                SocialImportPhotoStatus.BUFFERED_READY,
                SocialImportPhotoStatus.PROCESSING,
            ],
        )

        awaiting = next((row for row in rows if row["status"] == SocialImportPhotoStatus.AWAITING_REVIEW.value), None)
        buffered = next((row for row in rows if row["status"] == SocialImportPhotoStatus.BUFFERED_READY.value), None)
        processing = next((row for row in rows if row["status"] == SocialImportPhotoStatus.PROCESSING.value), None)
        return {"awaiting": awaiting, "buffered": buffered, "processing": processing}

    @staticmethod
    async def count_by_status(
        db,
        *,
        job_id: str,
        user_id: str,
    ) -> Dict[str, int]:
        rows = await _fetch_all(
            lambda: db.table("social_import_photos")
            .select("status")
            .eq("job_id", job_id)
            .eq("user_id", user_id)
        )
        return dict(Counter(row.get("status") or "unknown" for row in rows))

    @staticmethod
    async def upsert_photo_items(
        db,
        *,
        job_id: str,
        photo_id: str,
        user_id: str,
        items: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        if not items:
            return []

        rows: List[Dict[str, Any]] = []
        now_iso = _utc_now_iso()
        for item in items:
            # The table has no source photo columns.
            source = {
                key: item[key]
                for key in ("source_image_url", "source_image_storage_path")
                if item.get(key)
            }
            rows.append(
                {
                    "job_id": job_id,
                    "photo_id": photo_id,
                    "user_id": user_id,
                    "temp_id": item["temp_id"],
                    "name": item.get("name"),
                    "category": item.get("category") or "other",
                    "sub_category": item.get("sub_category"),
                    "colors": item.get("colors") or [],
                    "material": item.get("material"),
                    "pattern": item.get("pattern"),
                    "brand": item.get("brand"),
                    "confidence": item.get("confidence") or 0,
                    "bounding_box": item.get("bounding_box"),
                    "detailed_description": item.get("detailed_description"),
                    "generated_image_url": item.get("generated_image_url"),
                    "generated_thumbnail_url": item.get("generated_thumbnail_url") or item.get("generated_image_url"),
                    "generated_storage_path": item.get("generated_storage_path"),
                    "generation_error": item.get("generation_error"),
                    "status": item.get("status") or SocialImportItemStatus.GENERATED.value,
                    "metadata": {**(item.get("metadata") or {}), **source},
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }
            )

        result = await asyncio.to_thread(db.table("social_import_items").upsert(
            rows,
            on_conflict="job_id,temp_id",
        ).execute)
        return result.data or []

    @staticmethod
    async def list_items_for_photo(
        db,
        *,
        job_id: str,
        photo_id: str,
        user_id: str,
    ) -> List[Dict[str, Any]]:
        result = await asyncio.to_thread(
            db.table("social_import_items")
            .select("*")
            .eq("job_id", job_id)
            .eq("photo_id", photo_id)
            .eq("user_id", user_id)
            .order("created_at")
            .execute
        )
        return result.data or []

    @staticmethod
    async def list_unsaved_image_paths(
        db, *, job_id: str, user_id: str, keep_reviewable: bool = False
    ) -> Tuple[List[str], List[str]]:
        """Storage paths the job no longer needs: generated images and source photos.

        Skips photos an approval is saving right now and, with
        ``keep_reviewable``, those still up for review. Whether a wardrobe item
        uses a source photo is for the caller to check, after this read.
        """
        photos = await _fetch_all(
            lambda: db.table("social_import_photos")
            .select("id, status, metadata")
            .eq("job_id", job_id)
            .eq("user_id", user_id)
        )
        items = await _fetch_all(
            lambda: db.table("social_import_items")
            .select("photo_id, status, generated_storage_path")
            .eq("job_id", job_id)
            .eq("user_id", user_id)
        )
        kept = {
            p["id"]
            for p in photos
            if is_being_saved(p) or (keep_reviewable and p["status"] in _REVIEWABLE)
        }
        generated = [
            item.get("generated_storage_path")
            for item in items
            if item["status"] != SocialImportItemStatus.SAVED.value
            and item["photo_id"] not in kept
        ]
        sources = [
            (photo.get("metadata") or {}).get("source_image_storage_path")
            for photo in photos
            if photo["id"] not in kept
        ]
        return [p for p in generated if p], [p for p in sources if p]

    @staticmethod
    async def list_needed_sources(db, *, user_id: str) -> List[str]:
        """Storage paths of source photos that the user's imports may still save.

        Those of every unfinished photo; of a failed import only those up for
        review, because nothing else of it goes on.
        """
        jobs = await _fetch_all(
            lambda: db.table("social_import_jobs")
            .select("id, status")
            .eq("user_id", user_id)
            .not_.in_(
                "status",
                [SocialImportJobStatus.COMPLETED.value, SocialImportJobStatus.CANCELLED.value],
            )
        )
        if not jobs:
            return []
        failed = {j["id"] for j in jobs if j["status"] == SocialImportJobStatus.FAILED.value}
        photos = await _fetch_all(
            lambda: db.table("social_import_photos")
            .select("job_id, status, metadata")
            .eq("user_id", user_id)
            .in_("job_id", [j["id"] for j in jobs])
            .in_("status", [*_REVIEWABLE, *_UNPROCESSED])
        )
        sources = [
            (photo.get("metadata") or {}).get("source_image_storage_path")
            for photo in photos
            if photo["job_id"] not in failed or photo["status"] in _REVIEWABLE
        ]
        return [path for path in sources if path]

    @staticmethod
    async def update_item(
        db,
        *,
        job_id: str,
        photo_id: str,
        item_id: str,
        user_id: str,
        updates: Dict[str, Any],
        only_statuses: Optional[Iterable[SocialImportItemStatus]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Update one item; None when it is missing or not in ``only_statuses``."""
        payload = dict(updates)
        payload["updated_at"] = _utc_now_iso()
        query = (
            db.table("social_import_items")
            .update(payload)
            .eq("id", item_id)
            .eq("job_id", job_id)
            .eq("photo_id", photo_id)
            .eq("user_id", user_id)
        )
        if only_statuses is not None:
            query = query.in_("status", [status.value for status in only_statuses])
        result = await asyncio.to_thread(query.execute)
        rows = result.data or []
        return rows[0] if rows else None

    @staticmethod
    async def discard_items_for_photo(
        db, *, job_id: str, photo_id: str, user_id: str
    ) -> None:
        """Discard the photo's items, except those already in the wardrobe."""
        await asyncio.to_thread(
            db.table("social_import_items")
            .update(
                {
                    "status": SocialImportItemStatus.DISCARDED.value,
                    "updated_at": _utc_now_iso(),
                }
            )
            .eq("job_id", job_id)
            .eq("photo_id", photo_id)
            .eq("user_id", user_id)
            .neq("status", SocialImportItemStatus.SAVED.value)
            .execute
        )

    @staticmethod
    async def create_event(
        db,
        *,
        job_id: str,
        user_id: str,
        event_type: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        result = await asyncio.to_thread(
            db.table("social_import_events")
            .insert(
                {
                    "job_id": job_id,
                    "user_id": user_id,
                    "event_type": event_type,
                    "payload": payload,
                    "created_at": _utc_now_iso(),
                }
            )
            .execute
        )
        rows = result.data or []
        if not rows:
            return {}

        # A4-08: trim the per-job ledger to the newest EVENTS_PER_JOB_MAX rows.
        # PostgREST cannot express "delete everything older than rank N" in
        # one call, so find the id of the oldest row to keep and delete the
        # rest. Bounded by the index on (job_id, created_at, id).
        try:
            keep_result = await asyncio.to_thread(
                db.table("social_import_events")
                .select("id")
                .eq("job_id", job_id)
                .eq("user_id", user_id)
                .order("id", desc=True)
                .limit(EVENTS_PER_JOB_MAX)
                .execute
            )
            kept_ids = [
                row["id"]
                for row in keep_result.data or []
                if row.get("id") is not None
            ]
            if kept_ids:
                oldest_kept = min(kept_ids)
                await asyncio.to_thread(
                    db.table("social_import_events")
                    .delete()
                    .eq("job_id", job_id)
                    .eq("user_id", user_id)
                    .lt("id", oldest_kept)
                    .execute
                )
        except Exception as trim_err:  # noqa: BLE001 - trimming must not fail the publish
            logger.warning(
                "Failed to trim social import event ledger",
                extra={"job_id": job_id, "error": str(trim_err)[:300]},
            )

        return rows[0]

    @staticmethod
    async def list_events(
        db,
        *,
        job_id: str,
        user_id: str,
        after_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        query = (
            db.table("social_import_events")
            .select("*")
            .eq("job_id", job_id)
            .eq("user_id", user_id)
        )
        if after_id is not None:
            # Bounded replay after a known id: earliest-first, capped at
            # REPLAY_EVENTS_MAX so a client reconnecting from a very old id
            # cannot pull the entire retained history at once.
            query = query.gt("id", after_id).order("id").limit(REPLAY_EVENTS_MAX)
            result = await asyncio.to_thread(query.execute)
            return result.data or []

        # Fresh connect: newest REPLAY_EVENTS_MAX events, returned in
        # ascending id order for the SSE replay loop.
        query = query.order("id", desc=True).limit(REPLAY_EVENTS_MAX)
        result = await asyncio.to_thread(query.execute)
        return list(reversed(result.data or []))

    @staticmethod
    async def delete_job_artifacts(
        db,
        *,
        job_id: str,
        user_id: str,
    ) -> None:
        await asyncio.to_thread(
            db.table("social_import_auth_sessions")
            .delete()
            .eq("job_id", job_id)
            .eq("user_id", user_id)
            .execute
        )

    @staticmethod
    async def get_photo_with_items(
        db,
        *,
        job_id: str,
        photo: Optional[Dict[str, Any]],
        user_id: str,
    ) -> Optional[Dict[str, Any]]:
        if not photo:
            return None

        items = await SocialImportJobStore.list_items_for_photo(
            db,
            job_id=job_id,
            photo_id=photo["id"],
            user_id=user_id,
        )
        enriched = dict(photo)
        enriched["items"] = items
        return enriched
