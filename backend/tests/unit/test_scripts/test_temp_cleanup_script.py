"""Tests for scripts/cleanup_temp_assets.py (weekly temp-preview cleanup).

The script is imported by path (it lives in scripts/, not a package), the same
way test_storage_inventory_age.py loads its script. The pure helpers (_TMP_KEY_RE
matching, temp_source, age_hours) are tested directly; the async
_run dry-run/delete behavior is exercised against a fake backend with no
network.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import app

import pytest

from tests.utils.fake_db import FakeDB

BACKEND_ROOT = Path(app.__file__).resolve().parents[1]
SCRIPT_PATH = BACKEND_ROOT / "scripts" / "cleanup_temp_assets.py"

NAME = "0123456789abcdef0123456789abcdef"
NOW = datetime(2026, 8, 7, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def script():
    """Load cleanup_temp_assets.py by path and return the module object."""
    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))
    spec = importlib.util.spec_from_file_location("cleanup_temp_assets", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------- #
# key matching (pure)
# --------------------------------------------------------------------------- #
def test_tmp_key_re_matches_both_layouts(script):
    assert script._TMP_KEY_RE.fullmatch(f"tmp/u1/photoshoot/{NAME}.png")
    assert script._TMP_KEY_RE.fullmatch(f"tmp/u1/batch/{NAME}.webp")
    assert script._TMP_KEY_RE.fullmatch(f"tmp/u1/social-import/{NAME}.jpg")
    assert script._TMP_KEY_RE.fullmatch(f"u1/tmp/social-import/{NAME}.webp")
    # Current users/ layout (the new layout this script must also clean).
    assert script._TMP_KEY_RE.fullmatch(f"users/u1/tmp/photoshoot/{NAME}.png")
    assert script._TMP_KEY_RE.fullmatch(f"users/u1/tmp/batch/{NAME}.webp")


def test_tmp_key_re_rejects_canonical_and_generated_keys(script):
    # Canonical images are never temp and must never be matched.
    assert not script._TMP_KEY_RE.fullmatch(f"u1/items/{NAME}.jpg")
    assert not script._TMP_KEY_RE.fullmatch(f"u1/outfits/{NAME}.png")
    assert not script._TMP_KEY_RE.fullmatch(f"u1/sources/{NAME}.webp")
    # User-saved renders are NOT temp (30-day retention policy).
    assert not script._TMP_KEY_RE.fullmatch(f"generated/u1/try-on/{NAME}.png")
    assert not script._TMP_KEY_RE.fullmatch(f"u1/generated/try-on/{NAME}.png")
    # Wrong shapes: short names, non-image extensions, missing source segment.
    assert not script._TMP_KEY_RE.fullmatch("tmp/u1/photoshoot/short.png")
    assert not script._TMP_KEY_RE.fullmatch(f"tmp/u1/photoshoot/{NAME}.txt")
    assert not script._TMP_KEY_RE.fullmatch(f"u1/tmp/{NAME}.png")


def test_temp_source_extraction(script):
    # The source segment is index 2 in BOTH layouts.
    assert script.temp_source(f"tmp/u1/photoshoot/{NAME}.png") == "photoshoot"
    assert script.temp_source(f"u1/tmp/social-import/{NAME}.png") == "social-import"
    # Current users/ layout: the source segment is at index 3.
    assert script.temp_source(f"users/u1/tmp/batch/{NAME}.png") == "batch"
    assert script.temp_source(f"users/u1/tmp/social-import/{NAME}.webp") == "social-import"


def test_age_hours_round_trips(script):
    assert script.age_hours(NOW - timedelta(hours=3, minutes=15), NOW) == 3.25
    assert script.age_hours(None, NOW) is None
    # is_old_enough() reads a time without a zone as UTC; so must the audit.
    assert script.age_hours((NOW - timedelta(hours=2)).replace(tzinfo=None), NOW) == 2


# --------------------------------------------------------------------------- #
# async _run against a fake backend (no network)
# --------------------------------------------------------------------------- #
class _FakePageIter:
    def __init__(self, pages):
        self._pages = list(pages)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._pages:
            raise StopAsyncIteration
        return self._pages.pop(0)


class _FakePaginator:
    def __init__(self, pages):
        self._pages = list(pages)

    def paginate(self, **_kwargs):
        return _FakePageIter(self._pages)


class _FakeClient:
    def __init__(self, keys):
        self._pages = [{"Contents": [{"Key": k, "LastModified": NOW} for k in keys]}]

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return _FakePaginator(self._pages)


class _FakeBackend:
    def __init__(self, keys):
        self.keys = list(keys)
        self.deleted = []
        self.bucket = "test-bucket"
        self.endpoint_url = "https://s3.example.com"
        self._client = _FakeClient(self.keys)

    async def _get_client(self):
        return self._client

    async def delete_many(self, keys):
        self.deleted.extend(keys)
        return list(keys)


async def _noop_close():
    return None


def _patch_backend(script, backend, db=None):
    script.SupabaseDB = SimpleNamespace(get_service_client=lambda: db or FakeDB())
    script.get_storage_backend = lambda: backend
    script.close_storage_backend = _noop_close


@pytest.mark.asyncio
async def test_run_dry_run_never_deletes(script, tmp_path):
    backend = _FakeBackend(
        [
            f"tmp/u1/photoshoot/{NAME}.png",
            f"u1/items/{NAME}.jpg",
            f"generated/u1/try-on/{NAME}.png",
        ]
    )
    _patch_backend(script, backend)
    rc = await script._run(
        delete=False, audit_path=tmp_path / "audit.jsonl", min_age_hours=0, source=None
    )
    assert rc == 0
    assert backend.deleted == []
    assert not (tmp_path / "audit.jsonl").exists()


@pytest.mark.asyncio
async def test_run_delete_removes_only_tmp_objects(script, tmp_path):
    backend = _FakeBackend(
        [
            f"tmp/u1/photoshoot/{NAME}.png",
            f"tmp/u2/social-import/{NAME}.webp",
            f"u1/items/{NAME}.jpg",  # canonical -> never deleted
            f"generated/u1/try-on/{NAME}.png",  # user-saved -> never deleted
        ]
    )
    _patch_backend(script, backend)
    rc = await script._run(
        delete=True, audit_path=tmp_path / "audit.jsonl", min_age_hours=0, source=None
    )
    assert rc == 0
    assert sorted(backend.deleted) == [
        f"tmp/u1/photoshoot/{NAME}.png",
        f"tmp/u2/social-import/{NAME}.webp",
    ]
    audit = (tmp_path / "audit.jsonl").read_text()
    assert f"tmp/u1/photoshoot/{NAME}.png" in audit
    assert "u1/items" not in audit
    assert "generated/u1" not in audit


@pytest.mark.asyncio
async def test_run_source_filter_scopes_the_delete(script, tmp_path):
    backend = _FakeBackend(
        [f"tmp/u1/photoshoot/{NAME}.png", f"tmp/u1/batch/{NAME}.png"]
    )
    _patch_backend(script, backend)
    await script._run(
        delete=True,
        audit_path=tmp_path / "audit.jsonl",
        min_age_hours=0,
        source="photoshoot",
    )
    assert backend.deleted == [f"tmp/u1/photoshoot/{NAME}.png"]


@pytest.mark.asyncio
async def test_referenced_images_stay_even_without_an_age_window(script, tmp_path):
    waiting, leftover = (f"users/u1/tmp/social-import/{char * 32}.png" for char in "ab")
    backend = _FakeBackend([waiting, leftover])
    db = FakeDB({"social_import_items": [{"id": "i1", "generated_storage_path": waiting}]})
    _patch_backend(script, backend, db)

    rc = await script._run(delete=True, audit_path=tmp_path / "audit.jsonl", min_age_hours=0, source=None)

    assert rc == 0
    assert backend.deleted == [leftover]


@pytest.mark.asyncio
async def test_the_audit_does_not_call_a_refused_delete_a_delete(script, tmp_path, capsys):
    refused, gone = (f"users/u1/tmp/batch/{char * 32}.png" for char in "ab")
    backend = _FakeBackend([refused, gone])
    backend.delete_many = AsyncMock(return_value=[gone])
    _patch_backend(script, backend)

    code = await script._run(delete=True, audit_path=tmp_path / "audit.jsonl", min_age_hours=0, source=None)

    assert code == 1
    lines = [json.loads(line) for line in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert [(line["key"], line["action"]) for line in lines] == [(refused, "delete_failed"), (gone, "delete")]
    assert "deleted=1  failed=1" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_a_failed_read_stops_the_delete(script, tmp_path):
    class BrokenDB:
        def table(self, name):
            raise RuntimeError("gateway timeout")

    backend = _FakeBackend([f"users/u1/tmp/batch/{NAME}.png"])
    _patch_backend(script, backend, BrokenDB())

    rc = await script._run(delete=True, audit_path=tmp_path / "audit.jsonl", min_age_hours=0, source=None)

    assert rc == 2
    assert backend.deleted == []


def test_the_default_age_window_is_a_day(script, monkeypatch):
    seen = {}

    async def fake_run(**kwargs):
        seen.update(kwargs)
        return 0

    monkeypatch.delenv("MIN_AGE_HOURS", raising=False)
    monkeypatch.setattr(script, "_run", fake_run)
    monkeypatch.setattr(script, "get_storage_backend", lambda: _FakeBackend([]))
    monkeypatch.setattr("sys.argv", ["cleanup_temp_assets.py"])

    assert script.main() == 0
    assert seen["min_age_hours"] == 24
    assert seen["delete"] is False
