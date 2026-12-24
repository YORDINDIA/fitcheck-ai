"""Shared durable-job persistence for the in-memory batch/photoshoot job services.

Both :class:`BatchJobService` and :class:`PhotoshootJobService` keep jobs in
process memory (large base64 payloads are intentionally never serialized) while
mirroring a durable, payload-free summary row to hosted Supabase for
cross-worker recovery. This module owns the common persistence mechanics so the
two services differ only in their table name, status enum, and payload
builder:

- **CAS writes** - every update is a compare-and-set against the status we last
  successfully wrote, so a late write from an unwinding pipeline phase (or a
  second worker) can never overwrite a terminal row.
- **Coalesced flushing** - progress mutations only mark the job dirty; the
  cleanup-loop tick and terminal transitions write the row. This avoids
  the O(n^2) full-row write amplification of persisting on every SSE event.
- **External-terminal adoption** - when a CAS loses to another writer that
  already moved the row to a terminal state, the in-memory job adopts that
  state instead of silently diverging. A job that already ended here keeps the
  end it announced; only its progress is still written.
- **One write at a time** - ``job.persistence_lock`` is held for the whole of
  every update. Without it "not dirty" could mean "being written right now",
  and the quota release counted images in a row that did not show them yet.
- **Reconnect** - a job outlives the pooled client it was created with, so every
  statement goes through ``execute_with_reconnect``.
"""

from datetime import datetime
from typing import Any, Callable, Dict, FrozenSet, Iterable, Optional

from app.utils.datetime_util import parse_utc_datetime, utcnow
from app.utils.db import execute_with_reconnect


_END_COLUMNS = ("status", "error_message", "completed_at")


def _payload_ok(result: Any) -> bool:
    """postgrest-py returns falsy data for a zero-row CAS update."""
    data = getattr(result, "data", None)
    return data is None or bool(data)


class JobPersistenceStore:
    """CAS persistence for one in-memory job service's durable row."""

    def __init__(
        self,
        *,
        table: str,
        terminal_statuses: FrozenSet[Any],
        build_payload: Callable[..., Dict[str, Any]],
        cancelled_member: Any = None,
        create_only: FrozenSet[str] = frozenset(),
        logger: Any,
    ):
        self.table = table
        self.terminal_statuses = terminal_statuses
        self._build_payload = build_payload
        self._cancelled_member = cancelled_member
        # Columns another writer owns once the row exists.
        self._create_only = create_only
        self._logger = logger

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    @staticmethod
    def parse_created_at(value: Any) -> datetime:
        """Parse a persisted ``created_at`` (Z-suffixed or naive) as aware UTC."""
        return parse_utc_datetime(value) or utcnow()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def mark_dirty(self, job: Any) -> None:
        """Flag a job for a coalesced flush. No-op without a persistence db."""
        if job.persistence_db is not None:
            job.persistence_dirty = True

    async def create(self, job: Any) -> bool:
        """Insert the initial row (upsert, on_conflict=id). Called once per job.

        Exceptions propagate: a failed create is a real admission failure that
        routes already compensate for by releasing reserved quota.
        """
        if job.persistence_db is None:
            return True
        payload = self._build_payload(job)
        result = await self._execute(job, lambda t: t.upsert(payload, on_conflict="id"))
        ok = _payload_ok(result)
        if ok:
            job._persisted_status = job.status
            job.persistence_dirty = False
        else:
            self._logger.warning(
                "Persisted job create returned no row",
                extra={"job_id": job.job_id},
            )
        return ok

    async def flush(self, job: Any) -> bool:
        """Best-effort coalesced write of a dirty job.

        Returns True when the durable row reflects the job's in-memory state.
        Callers in read paths wrap this to stay best-effort; the cleanup loop
        calls it via :meth:`flush_all`.
        """
        async with job.persistence_lock:
            return await self.flush_locked(job)

    async def flush_locked(self, job: Any) -> bool:
        """:meth:`flush` for a caller that holds ``job.persistence_lock``."""
        if job.persistence_db is None:
            job.persistence_dirty = False
            return True
        if not job.persistence_dirty:
            return True

        return bool(await self._write(job))

    async def transition(
        self,
        job: Any,
        *,
        status: Any,
        error_message: Optional[str] = None,
    ) -> bool:
        """Required write for a terminal transition. Persistence lock held.

        Returns False when the row does not hold ``status`` afterwards: another
        writer ended the job first (that status is then adopted into memory),
        or the write could not be made. Exceptions propagate. Memory is the
        caller's to mutate; see ``InMemoryJobService._finish``.
        """
        if job.persistence_db is None:
            return True
        if not await self._write(job, status=status, error_message=error_message):
            return False
        return job._persisted_status == status

    async def read(self, job: Any, columns: str) -> Optional[Dict[str, Any]]:
        """Columns of the job's row. None means the row does not exist.

        A failed read raises: treating it as a missing row made callers give up
        on a row that is there and still says the job is running.
        """
        result = await self._execute(
            job,
            lambda t: t.select(columns)
            .eq("id", job.job_id)
            .eq("user_id", job.user_id)
            .maybe_single(),
        )
        return (getattr(result, "data", None) if result else None) or None

    async def flush_all(self, jobs: Iterable[Any]) -> None:
        """Flush every dirty job. Never raises (cleanup-loop tick)."""
        for job in jobs:
            if job.persistence_db is None or not job.persistence_dirty:
                continue
            try:
                await self.flush(job)
            except Exception as exc:
                self._logger.warning(
                    "Failed to flush persisted job",
                    job_id=job.job_id,
                    error_type=type(exc).__name__,
                )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _write(
        self, job: Any, *, status: Any = None, error_message: Optional[str] = None
    ) -> Optional[bool]:
        """Write the job; it stays dirty unless this succeeds or the row is gone.

        CAS the row to the job's state, re-anchoring once on its real status.

        True: the row holds the job's progress. False: the row does not exist.
        None: the CAS lost twice.

        A terminal status in the row is final. When another worker put it there
        the job adopts it, unless the job already ended (and said so) itself;
        either way the progress made here is written next to that status.
        """
        # Cleared before the write, not after: a mutation that lands while the
        # request is in flight must mark the job dirty again.
        job.persistence_dirty = False
        try:
            written = await self._compare_and_set(job, status, error_message)
        except Exception:
            job.persistence_dirty = True
            raise
        if written is None:
            job.persistence_dirty = True
        return written

    async def _compare_and_set(
        self, job: Any, status: Any, error_message: Optional[str]
    ) -> Optional[bool]:
        for _attempt in range(2):
            # Built per attempt: the job may have moved on during the re-read,
            # and a payload from before that would overwrite a newer row.
            anchor = job._persisted_status or job.status
            target = anchor if anchor in self.terminal_statuses else status or job.status
            payload = self._build_payload(job, status=target, error_message=error_message)
            if job.recovered_from_persistence:
                # A shell only ever changes how the job ended. Its progress is
                # a copy from the moment it was read; the row may be ahead.
                payload = {key: payload[key] for key in _END_COLUMNS if key in payload}
            for column in self._create_only:
                payload.pop(column, None)
            if await self._cas_update(job, payload, anchor):
                job._persisted_status = target
                return True
            db_status = await self._read_status(job)
            if db_status is None:
                return False
            if db_status in self.terminal_statuses and job.status not in self.terminal_statuses:
                self._adopt_external_terminal(job, db_status)
            job._persisted_status = self._normalize_adopted_status(job, db_status)
            if job.recovered_from_persistence and job._persisted_status in self.terminal_statuses:
                return True
        return None

    async def _execute(self, job: Any, build: Callable[[Any], Any]) -> Any:
        def attempt(db: Any) -> Any:
            result = build(db.table(self.table)).execute()
            job.persistence_db = db  # the client that works, for the next write
            return result

        return await execute_with_reconnect(
            attempt,
            job.persistence_db,
            extra={"operation": f"persist_{self.table}", "job_id": job.job_id},
        )

    async def _cas_update(self, job: Any, payload: Dict[str, Any], expected_status: Any) -> bool:
        """Compare-and-set update against the expected row status.

        Exceptions propagate so required writes surface real DB failures.
        """
        result = await self._execute(
            job,
            lambda t: t.update(payload)
            .eq("id", job.job_id)
            .eq("user_id", job.user_id)
            .eq("status", _status_value(expected_status)),
        )
        return _payload_ok(result)

    async def _read_status(self, job: Any) -> Optional[Any]:
        return (await self.read(job, "status") or {}).get("status")

    def _adopt_external_terminal(self, job: Any, db_status: Any) -> None:
        """Adopt a terminal status a second worker already persisted."""
        db_status = self._normalize_adopted_status(job, db_status)
        job.status = db_status
        job._persisted_status = db_status
        if self._cancelled_member is not None and db_status == self._cancelled_member:
            job.cancelled = True
            job.cancel_event.set()

    def _normalize_adopted_status(self, job: Any, db_status: Any) -> Any:
        """Convert a raw DB status string back to the job's status enum.

        The durable row stores plain strings while job consumers access
        ``job.status.value``; adopting the raw string directly would make
        later status/SSE reads raise AttributeError. Terminal members are the
        only values that reach this path, so the enum round-trip is safe.
        """
        if not isinstance(db_status, str):
            return db_status
        if hasattr(job.status, "value"):
            try:
                return type(job.status)(db_status)
            except ValueError:
                pass
        for member in self.terminal_statuses:
            if _status_value(member) == db_status:
                return member
        return db_status


def _status_value(status: Any) -> str:
    return status.value if hasattr(status, "value") else str(status)
