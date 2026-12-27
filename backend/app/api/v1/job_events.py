"""The SSE stream of an in-memory job, shared by the batch and photoshoot routes.

Installed apps parse these frames: tests/integration/test_job_sse_wire.py pins
the bytes.
"""

import asyncio
import json
from typing import Any, AsyncIterator, Dict, Optional, Type

from sse_starlette.sse import EventSourceResponse

from app.core.logging_config import get_context_logger
from app.services.in_memory_job_service import TERMINAL_EVENT_TYPES, InMemoryJobService
from app.utils.datetime_util import utcnow_iso
from app.utils.sse_queue import SSE_QUEUE_MAXSIZE, STREAM_OVERFLOW, note_consumed

logger = get_context_logger(__name__)

_LAST_EVENTS = TERMINAL_EVENT_TYPES | {STREAM_OVERFLOW}


def _frame(event: str, data: Any, event_id: Optional[int] = None) -> Dict[str, str]:
    frame = {"event": event, "data": json.dumps(data)}
    if event_id is not None:
        # Browsers send it back as Last-Event-ID when they reconnect.
        frame["id"] = str(event_id)
    return frame


def job_event_response(
    service: Type[InMemoryJobService],
    job: Any,
    *,
    total_images: int,
    last_event_id: Optional[str],
) -> EventSourceResponse:
    """Stream ``job``'s past events after ``last_event_id``, then live ones."""
    try:
        replay_after = max(0, int(last_event_id or 0))
    except (TypeError, ValueError):
        replay_after = 0
    return EventSourceResponse(
        _events(service, job, total_images, replay_after),
        headers={
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache, no-transform",
        },
        # SSE comment keep-alive; the app-level heartbeat is every 30s, longer
        # than many proxy idle timeouts.
        ping=15,
    )


async def _final_status(
    service: Type[InMemoryJobService], job: Any, replay_after: int
) -> AsyncIterator[Dict[str, str]]:
    status_data = await service.get_job_status(job.job_id)
    event_id = await service.get_terminal_event_id(job.job_id)
    # Skip a terminal event the client already acknowledged.
    if status_data and (event_id is None or event_id > replay_after):
        yield _frame(service.terminal_event_type(job.status), status_data, event_id)


async def _events(
    service: Type[InMemoryJobService], job: Any, total_images: int, replay_after: int
) -> AsyncIterator[Dict[str, str]]:
    queue: asyncio.Queue = asyncio.Queue(maxsize=SSE_QUEUE_MAXSIZE)

    history = await service.add_subscriber(job.job_id, queue, replay_after)
    if history is None:
        yield _frame("error", {"error": "Job not found"})
        return

    try:
        yield _frame("connected", {
            "job_id": job.job_id,
            "status": job.status.value,
            "total_images": total_images,
            "timestamp": utcnow_iso(),
        })

        if service.is_terminal(job):
            async for frame in _final_status(service, job, replay_after):
                yield frame
            return

        if service.is_interrupted(job):
            # A `job_recovered` event had no handler in any client, which kept
            # waiting. Send the terminal event they understand.
            status_data = await service.get_job_status(job.job_id)
            if status_data:
                status_data["error"] = service.interrupted_message
                yield _frame("job_failed", status_data)
            return

        for event in history:
            yield _frame(event["type"], event["data"], event.get("id"))
            if event["type"] in _LAST_EVENTS:
                return

        while True:
            try:
                # Items are (event, size); report consumption so the byte
                # budget tracks only buffered data.
                event, event_size = await asyncio.wait_for(queue.get(), timeout=30)
            except asyncio.TimeoutError:
                if service.is_terminal(job):
                    # Another worker ended the job, so nothing was broadcast here.
                    async for frame in _final_status(service, job, replay_after):
                        yield frame
                    return
                yield _frame("heartbeat", {"timestamp": utcnow_iso()})
                continue
            note_consumed(queue, event_size)
            yield _frame(event["type"], event["data"], event.get("id"))
            if event["type"] in _LAST_EVENTS:
                return

    except asyncio.CancelledError:
        # Client disconnected; no one left to receive a terminal event.
        pass
    except Exception:
        # Guarantee a terminal SSE event so clients never hang on a
        # silently-closed stream when an unexpected error occurs.
        logger.exception(
            f"Unexpected error in {service.kind} SSE generator",
            extra={"job_id": job.job_id},
        )
        yield _frame("job_failed", {
            "error": f"Internal error while streaming {service.kind} events",
            "timestamp": utcnow_iso(),
        })
    finally:
        await service.remove_subscriber(job.job_id, queue)
