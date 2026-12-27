"""Coverage-completing tests for app/services/ai_service.py.

Exercises the embedding pipeline (single, item, batch - success and every
failure branch) and the module-level client factory. The google-genai client is faked at the
module-level `_client` boundary (the SDK's sync `embed_content` is mocked, so
no network or event-loop weirdness); `parallel_with_retry` is stubbed for the
batch path.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from app.core.exceptions import AIServiceError
from app.services import ai_service as ai_module
from app.services.ai_service import AIService, EmbeddingService
from app.utils.parallel import ParallelResult


def _fake_client(embed_content=None) -> SimpleNamespace:
    return SimpleNamespace(models=SimpleNamespace(embed_content=embed_content or Mock()))


# =============================================================================
# Module-level client factory
# =============================================================================


def test_create_genai_client_returns_none_without_key(monkeypatch):
    monkeypatch.setattr(ai_module.settings, "AI_GEMINI_API_KEY", None)
    assert ai_module._create_genai_client() is None


def test_create_genai_client_raises_on_client_failure(monkeypatch):
    monkeypatch.setattr(ai_module.settings, "AI_GEMINI_API_KEY", "k")
    with patch.object(ai_module.genai, "Client", side_effect=RuntimeError("no client")):
        with pytest.raises(AIServiceError, match="Failed to initialize AI client"):
            ai_module._create_genai_client()


# =============================================================================
# EmbeddingService.generate_embedding
# =============================================================================


@pytest.mark.asyncio
async def test_generate_embedding_success():
    embed_content = Mock(
        return_value=SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1, 0.2])])
    )
    with patch.object(ai_module, "_client", _fake_client(embed_content)):
        result = await EmbeddingService.generate_embedding("hello world")

    assert result == [0.1, 0.2]
    call = embed_content.call_args
    assert call.kwargs["model"] == ai_module.settings.AI_GEMINI_EMBEDDING_MODEL
    assert call.kwargs["contents"] == "hello world"
    assert call.kwargs["config"].task_type == "RETRIEVAL_DOCUMENT"
    assert call.kwargs["config"].output_dimensionality == ai_module.settings.PINECONE_DIMENSION


@pytest.mark.asyncio
async def test_generate_embedding_without_client_raises():
    with patch.object(ai_module, "_client", None):
        with pytest.raises(AIServiceError, match="not configured"):
            await EmbeddingService.generate_embedding("hello")


@pytest.mark.asyncio
async def test_generate_embedding_empty_response_raises():
    with patch.object(ai_module, "_client", _fake_client(Mock(return_value=SimpleNamespace(embeddings=[])))):
        with pytest.raises(AIServiceError, match="empty response"):
            await EmbeddingService.generate_embedding("hello")


@pytest.mark.asyncio
async def test_generate_embedding_missing_values_raises():
    with patch.object(
        ai_module, "_client",
        _fake_client(Mock(return_value=SimpleNamespace(embeddings=[SimpleNamespace(values=None)]))),
    ):
        with pytest.raises(AIServiceError, match="empty response"):
            await EmbeddingService.generate_embedding("hello")


@pytest.mark.asyncio
async def test_generate_embedding_propagates_aiservice_error():
    with patch.object(
        ai_module, "_client", _fake_client(Mock(side_effect=AIServiceError("quota exhausted")))
    ):
        with pytest.raises(AIServiceError, match="quota exhausted"):
            await EmbeddingService.generate_embedding("hello")


@pytest.mark.asyncio
async def test_generate_embedding_wraps_unexpected_error():
    with patch.object(
        ai_module, "_client", _fake_client(Mock(side_effect=RuntimeError("boom")))
    ):
        with pytest.raises(AIServiceError, match="Failed to generate embedding: boom"):
            await EmbeddingService.generate_embedding("hello")


@pytest.mark.asyncio
async def test_generate_embedding_times_out_instead_of_hanging(monkeypatch):
    """A stalled provider call fails bounded at AI_EMBEDDING_TIMEOUT_S.

    The sync SDK retries 429/5xx with internal backoff, so a wedged
    embed_content can otherwise hold the request for minutes — the client's
    30s timeout then surfaces as a false "Connection Error" (2026-08-31
    check-duplicates RCA). TimeoutError must surface as AIServiceError so
    callers degrade (text fallback) instead of hanging.
    """
    import time

    monkeypatch.setattr(ai_module.settings, "AI_EMBEDDING_TIMEOUT_S", 0.05)

    def _hang(*_args, **_kwargs):
        time.sleep(1.0)  # outlives the deadline; wait_for must cut it off
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1])])

    with patch.object(ai_module, "_client", _fake_client(Mock(side_effect=_hang))):
        with pytest.raises(AIServiceError):
            await EmbeddingService.generate_embedding("hello")


# =============================================================================
# EmbeddingService.generate_item_embedding
# =============================================================================


@pytest.mark.asyncio
async def test_generate_item_embedding_combines_attributes():
    with patch.object(EmbeddingService, "generate_embedding", AsyncMock(return_value=[1.0])) as mock_gen:
        result = await EmbeddingService.generate_item_embedding({
            "id": "item-1",
            "name": "Denim Jacket",
            "category": "outerwear",
            "sub_category": "jacket",
            "colors": ["Blue", "Black"],
            "brand": "Levis",
            "tags": ["denim"],
            "material": "cotton",
        })

    assert result == [1.0]
    text = mock_gen.await_args.args[0]
    assert text == "Denim Jacket outerwear jacket Blue Black Levis denim cotton"


@pytest.mark.asyncio
async def test_generate_item_embedding_reads_null_lists_as_empty():
    """A cleared list is NULL in the row; the item must stay in similarity search."""
    embed = AsyncMock(return_value=[1.0])
    with patch.object(EmbeddingService, "generate_embedding", embed):
        await EmbeddingService.generate_item_embedding({"name": "Tee", "colors": None, "tags": None})

    embed.assert_awaited_once_with("Tee")


@pytest.mark.asyncio
async def test_generate_item_embedding_empty_item_raises():
    with pytest.raises(AIServiceError, match="no text content"):
        await EmbeddingService.generate_item_embedding({"id": "empty-item"})


# =============================================================================
# EmbeddingService.batch_generate_embeddings
# =============================================================================


@pytest.mark.asyncio
async def test_batch_generate_embeddings_empty_returns_empty():
    assert await EmbeddingService.batch_generate_embeddings([]) == []


@pytest.mark.asyncio
async def test_batch_generate_embeddings_success():
    results = [
        ParallelResult(success=True, data=[1.0], index=0),
        ParallelResult(success=True, data=[2.0], index=1),
    ]
    with patch.object(ai_module, "parallel_with_retry", AsyncMock(return_value=results)):
        embeddings = await EmbeddingService.batch_generate_embeddings(["a", "b"])
    assert embeddings == [[1.0], [2.0]]


@pytest.mark.asyncio
async def test_batch_generate_embeddings_only_retries_retryable_errors():
    """(AIServiceError, Exception) collapsed to (Exception,), retrying
    PERMANENT failures 3x with backoff; the batch path must opt into retries
    via should_retry=is_retryable_error like batch_extraction_service."""
    results = [
        ParallelResult(success=True, data=[1.0], index=0),
        ParallelResult(success=True, data=[2.0], index=1),
    ]
    with patch.object(ai_module, "parallel_with_retry", AsyncMock(return_value=results)) as pwr:
        await EmbeddingService.batch_generate_embeddings(["a", "b"])

    kwargs = pwr.await_args.kwargs
    assert kwargs["retryable_exceptions"] == (AIServiceError,)
    assert kwargs["should_retry"] is ai_module.is_retryable_error


@pytest.mark.asyncio
async def test_batch_generate_embeddings_failure_raises():
    results = [
        ParallelResult(success=True, data=[1.0], index=0),
        ParallelResult(success=False, error=ValueError("bad bytes"), index=1),
    ]
    with patch.object(ai_module, "parallel_with_retry", AsyncMock(return_value=results)):
        with pytest.raises(AIServiceError, match=r"indices \[1\]"):
            await EmbeddingService.batch_generate_embeddings(["a", "b"])


# =============================================================================
# AIService facade aliases
# =============================================================================


def test_aiservice_exposes_embedding_aliases():
    assert AIService.generate_embedding is EmbeddingService.generate_embedding
    assert AIService.generate_item_embedding is EmbeddingService.generate_item_embedding
    assert AIService.batch_generate_embeddings is EmbeddingService.batch_generate_embeddings
