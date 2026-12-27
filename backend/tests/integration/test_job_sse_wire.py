"""The bytes both job event routes send, compared with golden/job_sse_wire.json.

The file was recorded from the two separate generators that the shared one in
``app/api/v1/job_events.py`` replaced. Installed apps parse these frames, so a
difference here is a contract change. Only timestamps are masked.
"""

import asyncio
import json
import re
from pathlib import Path

import pytest

from app.api.v1 import batch_processing, photoshoot
from app.models.photoshoot import PhotoshootJobStatus
from app.services.batch_job_service import BatchJobService, BatchJobStatus
from app.services.photoshoot_job_service import PhotoshootJobService
from app.utils.sse_queue import overflow_event

GOLDEN = json.loads((Path(__file__).parent / "golden" / "job_sse_wire.json").read_text())

COMPLETED = {
    "batch": BatchJobStatus.COMPLETED,
    "photoshoot": PhotoshootJobStatus.COMPLETE,
}


class Wire:
    """One job and one client connected to its events route."""

    def __init__(self, engine, monkeypatch):
        self.engine = engine
        self.monkeypatch = monkeypatch
        self.service = BatchJobService if engine == "batch" else PhotoshootJobService

    async def create(self):
        self.monkeypatch.setattr(self.service, "_jobs", {})
        if self.engine == "batch":
            job = await BatchJobService.create_job("u1", [{"image_id": "i1", "image_base64": "abc"}])
        else:
            job = await PhotoshootJobService.create_job("u1", ["abc"], "aesthetic", 3)
        job.job_id = "job-1"
        self.service._jobs = {"job-1": job}
        self.job = job

    async def send(self, event_type, **data):
        await self.service.broadcast_event("job-1", event_type, data)

    def when_idle(self, *steps):
        """Run the next step instead of each 30 s wait on an empty queue."""
        real, pending = asyncio.wait_for, list(steps)

        async def wait_for(awaitable, timeout):
            if timeout != 30 or not self.job.subscribers[0].empty() or not pending:
                return await real(awaitable, timeout)
            awaitable.close()
            await pending.pop(0)()
            raise asyncio.TimeoutError

        self.monkeypatch.setattr(asyncio, "wait_for", wait_for)

    async def connect(self, last_event_id=None):
        """Status, headers and body exactly as the ASGI server gets them."""
        if self.engine == "batch":
            response = await batch_processing.batch_job_events(
                "job-1", user_id="u1", db=None, last_event_id=last_event_id
            )
        else:
            response = await photoshoot.photoshoot_job_events(
                "job-1", last_event_id=last_event_id, user={"id": "u1"}, db=None
            )
        sent = []

        async def send(message):
            sent.append(message)

        async def receive():
            await asyncio.Event().wait()

        await asyncio.wait_for(response({"type": "http"}, receive, send), 5)
        body = b"".join(m.get("body", b"") for m in sent).decode()
        return {
            "status": sent[0]["status"],
            "headers": sorted(f"{k.decode()}: {v.decode()}" for k, v in sent[0]["headers"]),
            "ping": response.ping_interval,
            "body": re.sub(r'("timestamp": ")[^"]+', r"\1<time>", body),
        }


async def _history(wire):
    await wire.send("started", total=3)
    await wire.send("image_complete", image_base64="AAA", image_url="https://i/1", note="é\n")
    await wire.send("image_complete", generated_image_base64="BBB", generated_image_url=None)


async def replay_then_live(wire):
    await _history(wire)

    async def more():
        await wire.send("image_complete", image_base64="LIVE", image_url="https://i/2")
        await wire.send("job_complete", done=True)
        await wire.send("too_late")

    wire.when_idle(more)
    return await wire.connect()


async def resume_after_an_id(wire):
    await _history(wire)
    await wire.send("job_complete", done=True)
    return await wire.connect("2")


async def invalid_last_event_id(wire):
    await _history(wire)
    await wire.send("job_failed", error="boom")
    return await wire.connect("nonsense")


async def slow_client_dropped(wire):
    async def overflow():
        wire.job.subscribers[0].put_nowait((overflow_event(), 0))

    wire.when_idle(overflow)
    return await wire.connect()


async def heartbeats_then_ended_elsewhere(wire):
    async def nothing():
        pass

    async def end():
        wire.job.status = type(wire.job.status)("cancelled")

    wire.when_idle(nothing, nothing, end)
    return await wire.connect()


async def finished_completed(wire):
    wire.job.status = COMPLETED[wire.engine]
    return await wire.connect()


async def finished_failed(wire):
    await wire.service.fail_job("job-1", "it broke")
    return await wire.connect()


async def finished_cancelled(wire):
    await wire.service.cancel_job("job-1", "u1")
    return await wire.connect()


async def finished_and_acknowledged(wire):
    await wire.service.fail_job("job-1", "it broke")
    return await wire.connect("1")


async def finished_without_a_snapshot(wire):
    wire.job.status = COMPLETED[wire.engine]
    wire.monkeypatch.setattr(wire.service, "get_job_status", _none)
    return await wire.connect()


async def interrupted(wire):
    wire.job.recovered_from_persistence = True
    return await wire.connect("7")


async def evicted_before_subscribing(wire):
    wire.monkeypatch.setattr(wire.service, "add_subscriber", _none)
    return await wire.connect()


async def unexpected_error(wire):
    wire.job.status = COMPLETED[wire.engine]
    wire.monkeypatch.setattr(wire.service, "get_job_status", _boom)
    return await wire.connect()


async def _none(*args, **kwargs):
    return None


async def _boom(*args, **kwargs):
    raise RuntimeError("status store exploded")


SCENARIOS = [
    replay_then_live,
    resume_after_an_id,
    invalid_last_event_id,
    slow_client_dropped,
    heartbeats_then_ended_elsewhere,
    finished_completed,
    finished_failed,
    finished_cancelled,
    finished_and_acknowledged,
    finished_without_a_snapshot,
    interrupted,
    evicted_before_subscribing,
    unexpected_error,
]


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ["batch", "photoshoot"])
@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_wire_output_is_unchanged(monkeypatch, engine, scenario):
    wire = Wire(engine, monkeypatch)
    await wire.create()
    assert await scenario(wire) == GOLDEN[f"{engine}/{scenario.__name__}"]
    assert wire.job.subscribers == []
