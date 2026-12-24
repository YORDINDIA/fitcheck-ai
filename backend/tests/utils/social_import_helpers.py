"""Shared fakes/scaffolding for the social-import pipeline test files.

The orchestration flows (test_social_import_pipeline_flows.py) and the
coverage-completing file (test_social_import_pipeline_service_coverage.py)
patch the same collaborators in the same way. Keeping one copy here stops the
fakes from silently diverging between the two files (they already drifted
once before this module existed).
"""

import asyncio
import base64
import collections
import copy
import itertools
import threading
from types import SimpleNamespace

from app.core.exceptions import AIServiceError
from app.models.social_import import (
    SocialImportJobStatus,
    SocialImportPhotoStatus,
)
from app.models.subscription import OperationType
from app.services import social_import_pipeline_service as pipeline_mod
from app.services.ai_settings_service import AISettingsService
from app.services.social_import_event_service import SocialImportEventService
from app.services.social_import_job_store import SocialImportJobStore
from app.services.social_import_pipeline_service import SocialImportPipelineService
from app.services.social_scraper_service import SocialScraperService
from app.services.storage_service import StorageService

from tests.utils.fake_db import FakeBuilder, FakeDB


def make_job(**overrides):
    """A realistic social_import_jobs row."""
    job = {
        "id": "job-1",
        "user_id": "user-1",
        "status": SocialImportJobStatus.PROCESSING.value,
        "platform": "instagram",
        "source_url": "https://www.instagram.com/example/",
        "normalized_url": "https://www.instagram.com/example/",
        "discovered_photos": 0,
        "total_photos": 0,
        "processed_photos": 0,
        "approved_photos": 0,
        "rejected_photos": 0,
        "failed_photos": 0,
        "auth_required": False,
        "discovery_completed": False,
        "error_message": None,
        "metadata": {},
    }
    job.update(overrides)
    return job


def make_photo(**overrides):
    photo = {
        "id": "photo-1",
        "job_id": "job-1",
        "user_id": "user-1",
        "ordinal": 1,
        "status": SocialImportPhotoStatus.PROCESSING.value,
        "source_photo_url": "https://example.com/photo.jpg",
    }
    photo.update(overrides)
    return photo


def make_discovery_result(**overrides):
    """A DiscoverPhotosResult-shaped fake (plain namespace is fine)."""
    data = {
        "requires_auth": False,
        "photos": [],
        "next_cursor": None,
        "exhausted": True,
        "metadata": {},
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def make_service(user_id="user-1", db=None):
    service = SocialImportPipelineService(user_id=user_id, db=db or SocialDB())
    # Keep any accidentally-untouched sleeps instant rather than 60s+.
    service.CAPACITY_RETRY_DELAYS_SECONDS = (0,)
    return service


def capacity_error():
    """The provider refuses because its own quota is used up."""
    error = AIServiceError("busy")
    error.error_kind = "upstream_quota"
    return error


def patch_store(monkeypatch, **fakes):
    """Install async fakes on SocialImportJobStore methods."""
    for name, fake in fakes.items():
        monkeypatch.setattr(SocialImportJobStore, name, staticmethod(fake))


def patch_event(monkeypatch, fake=None):
    events = []

    async def _publish(db, *, job_id, user_id, event_type, payload):
        events.append({"job_id": job_id, "event_type": event_type, "payload": payload})

    monkeypatch.setattr(SocialImportEventService, "publish", staticmethod(fake or _publish))
    return events


def _async_value(value):
    async def _inner(*args, **kwargs):
        return value

    return _inner


async def _noop_async(*args, **kwargs):
    return None


async def _identity_photo(db, *, job_id, photo, user_id):
    return photo


def patch_process_collaborators(monkeypatch, *, reserve=True, gen_reserve=True, items=None):
    """Standard fakes for _process_single_photo; override via kwargs."""

    async def fake_reserve_usage(user_id, operation_type, db, count=1):
        if operation_type == OperationType.EXTRACTION:
            return reserve
        return gen_reserve

    monkeypatch.setattr(AISettingsService, "reserve_usage", staticmethod(fake_reserve_usage))

    async def fake_fetch(url):
        return "data:image/jpeg;base64,aGVsbG8="

    monkeypatch.setattr(SocialScraperService, "fetch_photo_as_base64", staticmethod(fake_fetch))

    class FakeExtractionAgent:
        async def extract_multiple_items(self, image_base64):
            if items is None:
                raise AssertionError("unexpected extraction call")
            return {"items": items}

    class FakeGenerationAgent:
        def __init__(self):
            self.calls = []

        async def generate_product_image(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(image_base64="aGVsbG8=")

    fake_extraction = FakeExtractionAgent()
    fake_generation = FakeGenerationAgent()

    async def fake_get_extraction_agent(user_id, db):
        return fake_extraction

    async def fake_get_generation_agent(user_id, db):
        return fake_generation

    monkeypatch.setattr(pipeline_mod, "get_item_extraction_agent", fake_get_extraction_agent)
    monkeypatch.setattr(pipeline_mod, "get_image_generation_agent", fake_get_generation_agent)
    monkeypatch.setattr(
        pipeline_mod,
        "resolve_product_reference_image",
        lambda image, bbox, confidence, siblings: (image, "full"),
    )

    async def fake_upload_source(db, user_id, file_data, extension):
        return {"image_url": "https://src", "storage_path": "src-path"}

    async def fake_upload_temp(db, user_id, file_data, source):
        return {"image_url": "https://gen", "thumbnail_url": "https://thumb", "storage_path": "gen-path"}

    monkeypatch.setattr(StorageService, "upload_source_image", staticmethod(fake_upload_source))
    monkeypatch.setattr(StorageService, "upload_temp_generated_image", staticmethod(fake_upload_temp))
    return fake_extraction, fake_generation


# ---------------------------------------------------------------------------
# Real store + real event service over an in-memory database
# ---------------------------------------------------------------------------


class _SocialBuilder(FakeBuilder):
    """FakeBuilder plus what hosted Supabase does for the social tables:
    generated ids, foreign keys to ``items``, upserts that keep the row's id, results that are copies and
    never more than 1000 rows per response."""

    def execute(self):
        with self._db.guard:
            if self._mode == "insert":
                payload = self._payload if isinstance(self._payload, list) else [self._payload]
                self._payload = [self._with_id(row) for row in payload]
            self._check_item_reference()
            result = super().execute()
            if self._mode == "delete" and self._table == "items":
                gone = {row["id"] for row in result.data}
                images = self._db._rows_for("item_images")
                images[:] = [i for i in images if i["item_id"] not in gone]
            self._db.rows_read[self._table] += len(result.data)
            result.data = copy.deepcopy(result.data[:1000])
            return result

    def _check_item_reference(self):
        """The foreign keys to ``items``."""
        column = {
            ("item_images", "insert"): "item_id",
            ("social_import_items", "update"): "saved_item_id",
        }.get((self._table, self._mode))
        rows = self._payload if isinstance(self._payload, list) else [self._payload]
        wanted = {row[column] for row in rows if row.get(column)} if column else set()
        if wanted - {item["id"] for item in self._db._rows_for("items")}:
            raise RuntimeError("violates foreign key constraint")

    def _with_id(self, row):
        if self._on_conflict:
            keys = self._on_conflict.split(",")
            for existing in self._db._rows_for(self._table):
                if all(existing.get(key) == row.get(key) for key in keys):
                    return {**existing, **row}
        return {"id": next(self._db.ids), **row}


class SocialDB(FakeDB):
    def __init__(self, rows=None):
        super().__init__(rows=rows)
        self.guard = threading.Lock()
        self.ids = itertools.count(1)
        self.rows_read = collections.Counter()

    def table(self, name):
        return _SocialBuilder(self, name)


class SocialWorld:
    """One import job with fake providers, storage and quota around the real
    pipeline, store and event service.

    ``extracting`` maps a source URL to a gate the extraction call waits on;
    ``extracted``/``generated`` record every provider call.
    """

    def __init__(self, monkeypatch, *, photos=3, items_per_photo=1, job=None, statuses=None):
        self.db = SocialDB(
            {
                "social_import_jobs": [make_job(**{"discovery_completed": True, **(job or {})})],
                "social_import_photos": [
                    make_photo(
                        id=f"photo-{n}",
                        ordinal=n,
                        source_photo_url=f"https://ig/{n}.jpg",
                        status=(statuses or {}).get(n, SocialImportPhotoStatus.QUEUED.value),
                        metadata={},
                    )
                    for n in range(1, photos + 1)
                ],
            }
        )
        self.items_per_photo = items_per_photo
        self.gates = {}
        self.extracted = []
        self.generated = []
        self.extraction_error = None
        self.generation_error = None
        self.temp = set()
        self.saved = []
        self.quota = {}
        self.limits = {}
        self.sources = set()
        monkeypatch.setattr(SocialImportPipelineService, "UNMARK_RETRY_DELAY_SECONDS", 0)
        self._install(monkeypatch)

    def service(self):
        service = SocialImportPipelineService(user_id="user-1", db=self.db)
        service.CAPACITY_RETRY_DELAYS_SECONDS = (0,)
        return service

    def rows(self, table):
        return self.db._rows_for(f"social_import_{table}")

    @property
    def job(self):
        return self.rows("jobs")[0]

    def photo(self, n):
        return next(p for p in self.rows("photos") if p["id"] == f"photo-{n}")

    def events(self, *types):
        names = [e["event_type"] for e in self.rows("events")]
        return [n for n in names if n in types] if types else names

    def add_items(self, n, count=1, status="generated"):
        for i in range(count):
            path = f"temp/seed-{n}-{i}"
            self.temp.add(path)
            self.rows("items").append(
                {
                    "id": f"item-{n}-{i}", "job_id": "job-1", "photo_id": f"photo-{n}",
                    "user_id": "user-1", "temp_id": f"seed-{n}-{i}", "category": "tops",
                    "generated_storage_path": path, "status": status, "metadata": {},
                }
            )

    def add_source(self, n):
        """Give photo ``n`` and its items their stored original."""
        path = f"sources/{n}.jpg"
        self.sources.add(path)
        items = [i for i in self.rows("items") if i["photo_id"] == f"photo-{n}"]
        for row in (self.photo(n), *items):
            row["metadata"] = {"source_image_storage_path": path}
        return path

    async def until(self, condition):
        async def _poll():
            while not condition():
                await asyncio.sleep(0.001)

        await asyncio.wait_for(_poll(), 5)

    async def drained(self):
        """Wait until no run is live for the job."""
        await self.until(lambda: "job-1" not in SocialImportPipelineService._tasks)

    def _install(self, monkeypatch):
        world = self

        async def check(user_id, operation_type, db, count=1):
            op = getattr(operation_type, "value", operation_type)
            limit = world.limits.get(op, 10**6)
            return {"allowed": world.quota.get(op, 0) + count <= limit}

        async def reserve(user_id, operation_type, db, count=1):
            op = getattr(operation_type, "value", operation_type)
            if not (await check(user_id, operation_type, db, count))["allowed"]:
                return False
            world.quota[op] = world.quota.get(op, 0) + count
            return True

        async def release(user_id, operation_type, db, count=1):
            op = getattr(operation_type, "value", operation_type)
            world.quota[op] = world.quota.get(op, 0) - count

        async def fetch(url):
            return base64.b64encode(url.encode()).decode()

        class Extraction:
            async def extract_multiple_items(self, image_base64):
                url = base64.b64decode(image_base64).decode()
                world.extracted.append(url)
                gate = world.gates.get(url)
                if gate is not None:
                    await gate.wait()
                if world.extraction_error is not None:
                    raise world.extraction_error
                n = url.rsplit("/", 1)[-1]
                return {
                    "items": [
                        # Random in the real agent: no two extractions agree.
                        {"temp_id": f"{n}-{i}-{next(world.db.ids)}", "category": "tops"}
                        for i in range(world.items_per_photo)
                    ]
                }

        class Generation:
            async def generate_product_image(self, **kwargs):
                world.generated.append(kwargs)
                await asyncio.sleep(0)
                if world.generation_error is not None:
                    raise world.generation_error
                return SimpleNamespace(image_base64="aGVsbG8=")

        async def upload_source(db, user_id, file_data, extension):
            name = file_data.decode().rsplit("/", 1)[-1]
            world.sources.add(f"sources/{name}")
            return {"image_url": f"https://src/{name}", "storage_path": f"sources/{name}"}

        async def upload_temp(db, user_id, file_data, source):
            path = f"temp/{next(world.db.ids)}"
            await asyncio.sleep(0)
            world.temp.add(path)
            return {"image_url": f"https://{path}", "thumbnail_url": None, "storage_path": path}

        async def cleanup_temp(db, paths):
            await asyncio.sleep(0)
            world.temp.difference_update(paths)
            world.sources.difference_update(paths)

        async def copy_temp(db, user_id, temp_storage_path, filename_hint):
            await asyncio.sleep(0)
            if temp_storage_path not in world.temp:
                raise RuntimeError("NoSuchKey")
            world.saved.append(temp_storage_path)
            return {"image_url": "https://i", "thumbnail_url": "https://t", "storage_path": "items/x"}

        async def embed(item):
            return None

        monkeypatch.setattr(AISettingsService, "check_rate_limit", staticmethod(check))
        monkeypatch.setattr(AISettingsService, "reserve_usage", staticmethod(reserve))
        monkeypatch.setattr(AISettingsService, "release_usage", staticmethod(release))
        monkeypatch.setattr(SocialScraperService, "fetch_photo_as_base64", staticmethod(fetch))
        monkeypatch.setattr(pipeline_mod, "get_item_extraction_agent", _async_value(Extraction()))
        monkeypatch.setattr(pipeline_mod, "get_image_generation_agent", _async_value(Generation()))
        monkeypatch.setattr(
            pipeline_mod, "resolve_product_reference_image",
            lambda image, bbox, confidence, siblings: (None, "none"),
        )
        monkeypatch.setattr(pipeline_mod.AIService, "generate_item_embedding", staticmethod(embed))
        monkeypatch.setattr(StorageService, "upload_source_image", staticmethod(upload_source))
        monkeypatch.setattr(StorageService, "upload_temp_generated_image", staticmethod(upload_temp))
        monkeypatch.setattr(StorageService, "cleanup_temp_images", staticmethod(cleanup_temp))
        monkeypatch.setattr(StorageService, "copy_temp_image_to_item", staticmethod(copy_temp))
