"""Tests for the DB key reads in scripts/storage_inventory.py.

PostgREST returns at most 1,000 rows per request. The script used to read each
table with one unpaginated call, so the key set silently missed most live
photos. The orphan math then flagged them, and ``--delete`` would have removed
them. These tests pin two rules:

  * every table is read to the end, past the 1,000-row cap;
  * a failed read stops the run before any report or deletion.

The database is an in-memory fake that enforces the same row cap. The bucket is
a fake too. Nothing touches the network.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import app

import pytest

from app.services.storage_cleanup import REFERENCE_COLUMNS

BACKEND_ROOT = Path(app.__file__).resolve().parents[1]
SCRIPT_PATH = BACKEND_ROOT / "scripts" / "storage_inventory.py"
SERVER_ROW_CAP = 1000
OLD = datetime(2020, 1, 1, tzinfo=timezone.utc)  # far past any grace window
ORPHAN = "users/u1/items/orphan.jpg"


@pytest.fixture(scope="module")
def script():
    """Load storage_inventory.py by path and return the module object."""
    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))
    spec = importlib.util.spec_from_file_location("storage_inventory_db", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeDB:
    """Stands in for the Supabase client. Each response stops at the row cap."""

    def __init__(self, rows=None, failing=()):
        self.rows = rows or {}
        self.failing = set(failing)

    def table(self, name):
        return _FakeTable(self, name)


class _FakeTable:
    def __init__(self, db, name):
        self.db = db
        self.name = name

    def select(self, columns):
        return _FakeQuery(self)


class _FakeQuery:
    def __init__(self, table):
        self.table = table
        self.after = None
        self.limit_to = SERVER_ROW_CAP

    def gt(self, column, value):
        assert column == "id"
        self.after = value
        return self

    def order(self, column):
        assert column == "id"
        return self

    def limit(self, count):
        self.limit_to = min(count, SERVER_ROW_CAP)
        return self

    def execute(self):
        name = self.table.name
        if name in self.table.db.failing:
            raise RuntimeError(f"{name} is unavailable")
        rows = sorted(self.table.db.rows.get(name, []), key=lambda row: row["id"])
        if self.after is not None:
            rows = [row for row in rows if row["id"] > self.after]
        return SimpleNamespace(data=rows[: self.limit_to])


class _FakeBackend:
    endpoint_url = "https://storage.example"
    bucket = "fake-bucket"

    def __init__(self):
        self.deleted = []

    async def delete_many(self, keys):
        self.deleted.extend(keys)
        return list(keys)

    async def close(self):
        return None


def _item_rows(count):
    """``count`` item_images rows. Each one points at its own bucket key."""
    return [{"id": f"{i:05d}", "storage_path": f"users/u1/items/item-{i:05d}.jpg"} for i in range(count)]


def _run_once(script, monkeypatch, tmp_path, db, delete, bucket_keys=()):
    """Run the inventory against ``db``. Returns ``(exit_code, backend, audit)``."""
    backend = _FakeBackend()
    # Every referenced item is in the bucket, and one orphan is too.
    items = [row["storage_path"] for row in db.rows.get("item_images", [])]
    listing = dict.fromkeys([*items, *bucket_keys, ORPHAN], OLD)

    async def fake_listing(_backend):
        return dict(listing)

    monkeypatch.setattr(script, "SupabaseDB", SimpleNamespace(get_service_client=lambda: db))
    monkeypatch.setattr(script, "_list_with_mtime", fake_listing)
    audit = tmp_path / "audit.jsonl"
    code = asyncio.run(
        script._run(
            delete=delete,
            audit_path=audit,
            orphan_list=None,
            min_age_hours=2,
            backend=backend,
        )
    )
    return code, backend, audit


def test_fake_database_enforces_the_row_cap():
    # Guard on the fake itself. A single read must come back short.
    db = _FakeDB({"item_images": _item_rows(2500)})
    page = db.table("item_images").select("id").execute().data
    assert len(page) == SERVER_ROW_CAP


@pytest.mark.parametrize("table", sorted(REFERENCE_COLUMNS))
def test_any_failed_read_blocks_delete(script, monkeypatch, tmp_path, table):
    db = _FakeDB({"item_images": _item_rows(3)}, failing={table})
    code, backend, audit = _run_once(script, monkeypatch, tmp_path, db, delete=True)
    assert code == 2
    assert backend.deleted == []
    assert not audit.exists()


def test_failed_read_stops_the_dry_run_report(script, monkeypatch, tmp_path, capsys):
    db = _FakeDB({"item_images": _item_rows(3)}, failing={"users"})
    code, backend, _audit = _run_once(script, monkeypatch, tmp_path, db, delete=False)
    out, err = capsys.readouterr()
    assert code == 2
    assert backend.deleted == []
    assert "ORPHAN" not in out
    assert "DB read(s) failed" in err


def test_delete_removes_only_the_orphan_when_reads_succeed(script, monkeypatch, tmp_path):
    db = _FakeDB({"item_images": _item_rows(3)})
    code, backend, audit = _run_once(script, monkeypatch, tmp_path, db, delete=True)
    assert code == 0
    # Referenced items stay. Only the unreferenced orphan is deleted.
    assert backend.deleted == [ORPHAN]
    assert audit.exists()


def test_the_audit_does_not_call_a_refused_delete_a_delete(script, monkeypatch, tmp_path, capsys):
    async def refuse(_backend, _keys):
        return []

    monkeypatch.setattr(_FakeBackend, "delete_many", refuse)
    code, _backend, audit = _run_once(script, monkeypatch, tmp_path, _FakeDB({}), delete=True)
    assert code == 1
    assert [json.loads(line)["action"] for line in audit.read_text().splitlines()] == ["delete_failed"]
    assert "deleted=0  failed=1" in capsys.readouterr().out


def test_images_of_an_import_that_waits_for_review_are_kept(script, monkeypatch, tmp_path):
    # The generated image is a tmp/ key, the original is only in the photo's metadata.
    generated, original = "users/u1/tmp/social-import/a.png", "users/u1/sources/b.jpg"
    db = _FakeDB(
        {
            "social_import_items": [{"id": "1", "generated_storage_path": generated}],
            "social_import_photos": [{"id": "1", "metadata": {"source_image_storage_path": original}}],
        }
    )
    code, backend, _audit = _run_once(
        script, monkeypatch, tmp_path, db, delete=True, bucket_keys=[generated, original]
    )
    assert code == 0
    assert backend.deleted == [ORPHAN]


def test_images_that_a_row_names_in_another_form_are_kept(script, monkeypatch, tmp_path):
    """The delete must ask the shared rule, not compare the exact keys."""
    name = "0123456789abcdef0123456789abcdef"
    image, thumb = f"users/u1/items/{name}.png", f"users/u1/items/{name}_thumb.webp"
    db = _FakeDB({"items": [{"id": "1", "source_image_storage_path": f"u1/items/{name}.png"}]})

    code, backend, _audit = _run_once(script, monkeypatch, tmp_path, db, delete=True, bucket_keys=[image, thumb])

    assert code == 0
    assert backend.deleted == [ORPHAN]


class _MidwayFailClient:
    """Lists one page of bucket objects, then fails the listing."""

    def get_paginator(self, _name):
        return self

    async def paginate(self, **_kwargs):
        yield {"Contents": [{"Key": ORPHAN, "LastModified": OLD}]}
        raise RuntimeError("listing dropped mid-way")


class _MidwayFailBackend:
    bucket = "fitcheck-test"

    def __init__(self):
        self.deleted = []

    async def _get_client(self):
        return _MidwayFailClient()

    async def delete_many(self, keys):
        self.deleted.extend(keys)
        return list(keys)

    async def close(self):
        return None


def test_failed_bucket_listing_stops_before_any_report_or_delete(script, monkeypatch, tmp_path):
    # A partial bucket listing gives a wrong report and can hide live objects
    # from the orphan math. The run stops before it reads the DB or deletes.
    db = _FakeDB({"item_images": _item_rows(3)})
    backend = _MidwayFailBackend()

    def db_read_after_failed_listing(*_args, **_kwargs):
        pytest.fail("the DB was read after the bucket listing failed")

    monkeypatch.setattr(script, "SupabaseDB", SimpleNamespace(get_service_client=lambda: db))
    monkeypatch.setattr(script, "read_storage_references", db_read_after_failed_listing)
    audit = tmp_path / "audit.jsonl"
    code = asyncio.run(script._run(delete=True, audit_path=audit, orphan_list=None, min_age_hours=2, backend=backend))
    assert code == 2
    assert backend.deleted == []
    assert not audit.exists()
