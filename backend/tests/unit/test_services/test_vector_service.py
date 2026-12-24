"""
Tests for VectorService (Pinecone wrapper): upsert/delete/search/index
management and the module-level singleton.

The Pinecone client is never constructed: ``service._pc`` / ``service._index``
are injected as Mocks, and the ``pc``/``index`` property tests patch the
``Pinecone`` class itself. All SDK calls run through ``asyncio.to_thread``, so
plain Mocks are sufficient for the thread-offloaded calls.
"""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.core.config import settings
from app.services import vector_service as svc
from app.services.vector_service import VectorService, VectorStoreError


@pytest.fixture(autouse=True)
def _reset_singleton(monkeypatch):
    """Each test starts with a fresh module-level singleton."""
    monkeypatch.setattr(svc, "_vector_service", None)


@pytest.fixture
def service():
    """A VectorService with mocked Pinecone client/index wired in directly."""
    instance = VectorService()
    instance._pc = Mock()
    instance._index = Mock()
    return instance


def _match(item_id: str, score: float = 0.9, metadata=None) -> SimpleNamespace:
    return SimpleNamespace(id=item_id, score=score, metadata=metadata)


# ---------------------------------------------------------------------------
# Client/index property construction
# ---------------------------------------------------------------------------


def test_pc_property_creates_pinecone_client_once(monkeypatch):
    monkeypatch.setattr(settings, "PINECONE_API_KEY", "test-pinecone-key")
    fake_pinecone = Mock()
    monkeypatch.setattr(svc, "Pinecone", fake_pinecone)

    service = VectorService()
    client = service.pc

    assert client is service.pc
    fake_pinecone.assert_called_once_with(api_key="test-pinecone-key")


def test_index_property_creates_index_once():
    service = VectorService()
    service._pc = Mock()

    idx = service.index

    assert idx is service.index
    service._pc.Index.assert_called_once_with(settings.PINECONE_INDEX_NAME)


# ---------------------------------------------------------------------------
# ITEM OPERATIONS
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_upsert_item_success(service):
    assert await service.upsert_item(
        "item-1", [0.1, 0.2], {"user_id": "u1", "brand": None, "tags": ["a", None, "b"]}
    ) is True

    service._index.upsert.assert_called_once_with(
        vectors=[("item-1", [0.1, 0.2], {"user_id": "u1", "tags": ["a", "b"]})]
    )


@pytest.mark.asyncio
async def test_upsert_item_error_returns_false(service):
    service._index.upsert.side_effect = RuntimeError("pinecone down")

    assert await service.upsert_item("item-1", [0.1], {"user_id": "u1"}) is False


@pytest.mark.asyncio
async def test_delete_item_success(service):
    assert await service.delete_item("item-1") is True
    service._index.delete.assert_called_once_with(ids=["item-1"])


@pytest.mark.asyncio
async def test_delete_item_error_returns_false(service):
    service._index.delete.side_effect = RuntimeError("boom")

    assert await service.delete_item("item-1") is False


@pytest.mark.asyncio
async def test_batch_delete_empty_returns_zero(service):
    assert await service.batch_delete([]) == 0
    service._index.delete.assert_not_called()


@pytest.mark.asyncio
async def test_batch_delete_success(service):
    assert await service.batch_delete(["a", "b"]) == 2
    service._index.delete.assert_called_once_with(ids=["a", "b"])


@pytest.mark.asyncio
async def test_batch_delete_error_returns_zero(service):
    service._index.delete.side_effect = RuntimeError("boom")

    assert await service.batch_delete(["a"]) == 0


@pytest.mark.asyncio
async def test_delete_user_items_deletes_found_ids(service):
    service._index.query.return_value = SimpleNamespace(
        matches=[_match("a"), _match("b")]
    )

    assert await service.delete_user_items("u1") == 2

    service._index.query.assert_called_once_with(
        vector=[0.0] * settings.PINECONE_DIMENSION,
        filter={"user_id": {"$eq": "u1"}},
        top_k=10000,
        include_metadata=False,
    )
    service._index.delete.assert_called_once_with(ids=["a", "b"])


@pytest.mark.asyncio
async def test_delete_user_items_with_no_matches(service):
    service._index.query.return_value = SimpleNamespace(matches=[])

    assert await service.delete_user_items("u1") == 0
    service._index.delete.assert_not_called()


@pytest.mark.asyncio
async def test_delete_user_items_error_returns_zero(service):
    service._index.query.side_effect = RuntimeError("boom")

    assert await service.delete_user_items("u1") == 0


# ---------------------------------------------------------------------------
# SEARCH OPERATIONS
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_find_similar_builds_filters_filters_matches_and_slices(service):
    service._index.query.return_value = SimpleNamespace(
        matches=[
            _match("excluded", 0.95, {"category": "tops"}),
            _match("weak", 0.1, None),
            _match("hit-1", 0.8, {"category": "tops"}),
            _match("hit-2", 0.7, None),
            _match("hit-3", 0.6, {"category": "tops"}),  # beyond top_k
        ]
    )

    result = await service.find_similar(
        embedding=[0.5, 0.5],
        user_id="u1",
        category="tops",
        colors=["red", "blue"],
        exclude_item_ids=["excluded"],
        top_k=2,
        min_score=0.5,
    )

    assert [r["item_id"] for r in result] == ["hit-1", "hit-2"]
    assert result[1]["metadata"] == {}  # None metadata becomes {}
    service._index.query.assert_called_once_with(
        vector=[0.5, 0.5],
        filter={
            "user_id": {"$eq": "u1"},
            "category": {"$eq": "tops"},
            "colors": {"$in": ["red", "blue"]},
        },
        top_k=4,
        include_metadata=True,
    )


@pytest.mark.asyncio
async def test_find_similar_never_searches_the_items_of_everyone(service):
    service._index.query.return_value = SimpleNamespace(matches=[])

    with pytest.raises(TypeError):
        await service.find_similar([0.5])
    assert await service.find_similar([0.5], user_id="") == []

    service._index.query.assert_called_once_with(
        vector=[0.5], filter={"user_id": {"$eq": ""}}, top_k=20, include_metadata=True
    )


@pytest.mark.asyncio
async def test_find_similar_error_raises_vector_store_error(service):
    """A store outage must surface as VectorStoreError (HTTP 503), not a
    silently-empty result list that looks identical to 'no matches' (A3-21)."""
    service._index.query.side_effect = RuntimeError("boom")

    with pytest.raises(VectorStoreError):
        await service.find_similar([0.5], user_id="u1")


# ---------------------------------------------------------------------------
# INDEX MANAGEMENT
# ---------------------------------------------------------------------------


def test_create_index_when_index_exists_skips_creation(service):
    service._pc.list_indexes.return_value = [
        SimpleNamespace(name="other"),
        SimpleNamespace(name=settings.PINECONE_INDEX_NAME),
    ]

    assert service.create_index() is True
    service._pc.create_index.assert_not_called()


def test_create_index_creates_missing_index(service):
    service._pc.list_indexes.return_value = [SimpleNamespace(name="other")]

    assert service.create_index() is True

    call = service._pc.create_index.call_args
    assert call.kwargs["name"] == settings.PINECONE_INDEX_NAME
    assert call.kwargs["dimension"] == settings.PINECONE_DIMENSION
    assert call.kwargs["metric"] == "cosine"
    assert call.kwargs["spec"].cloud == "aws"
    assert call.kwargs["spec"].region == "us-east-1"


def test_create_index_error_returns_false(service):
    service._pc.list_indexes.side_effect = RuntimeError("boom")

    assert service.create_index() is False


# ---------------------------------------------------------------------------
# UTILITY METHODS
# ---------------------------------------------------------------------------


def test_prepare_metadata_drops_none_and_normalizes_types():
    cleaned = VectorService._prepare_metadata(
        {
            "none": None,
            "str": "text",
            "int": 3,
            "float": 1.5,
            "bool": True,
            "list": [1, None, "x"],
            "dict": {"nested": True},
        }
    )

    assert cleaned == {
        "str": "text",
        "int": 3,
        "float": 1.5,
        "bool": True,
        "list": ["1", "x"],
        "dict": "{'nested': True}",
    }


# ---------------------------------------------------------------------------
# SINGLETON
# ---------------------------------------------------------------------------


def test_get_vector_service_returns_singleton():
    first = svc.get_vector_service()
    second = svc.get_vector_service()

    assert isinstance(first, VectorService)
    assert first is second


def test_get_vector_service_resets_after_singleton_cleared(monkeypatch):
    monkeypatch.setattr(svc, "_vector_service", None)
    first = svc.get_vector_service()
    monkeypatch.setattr(svc, "_vector_service", None)
    second = svc.get_vector_service()

    assert first is not second
