"""
AI service for FitCheck AI.

This service provides AI-powered features for the application.
Following the server-side architecture:
- Item extraction: Server-side via AI Provider Service (OpenAI/Custom)
- Outfit generation: Server-side via AI Provider Service image generation
- Embeddings & matching: Server-side via Gemini Embeddings + Pinecone

@see https://docs.fitcheck.ai/technical/architecture
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any, Dict, List

from google import genai
from google.genai import types
from supabase import Client
from app.core.config import settings
from app.core.logging_config import get_context_logger
from app.core.exceptions import AIServiceError
from app.utils.parallel import parallel_with_retry
from app.utils.retry import is_retryable_error

logger = get_context_logger(__name__)

def _create_genai_client() -> genai.Client | None:
    if not settings.AI_GEMINI_API_KEY:
        logger.info("AI_GEMINI_API_KEY is not set; server-side embeddings are disabled.")
        return None

    try:
        return genai.Client(api_key=settings.AI_GEMINI_API_KEY)
    except Exception as e:
        logger.error(
            "Failed to initialize Gemini client",
            error=str(e),
        )
        raise AIServiceError(f"Failed to initialize AI client: {str(e)}")


_client = _create_genai_client()

# Embeddings run on a dedicated, bounded executor instead of the default
# one shared with every other asyncio.to_thread call. The sync Gemini SDK
# cannot be cancelled once running, so a stalled provider call keeps its
# worker busy until it returns; isolating them here means worst case the
# embedding lane backs up (and wait_for surfaces AIServiceError) without
# starving database/storage to_thread work on the shared pool.
#
# The executor is created lazily and torn down in main.lifespan, so a
# stalled call cannot delay deploy termination past SIGTERM and an
# in-process reload simply recreates it. An admission gate sized 2x the
# workers bounds how many calls sit in the executor queue; the gate is
# awaited OUTSIDE the per-call timeout so queue-wait never consumes the
# deadline (only actual Gemini execution does).
_EMBEDDING_EXECUTOR: ThreadPoolExecutor | None = None

# Loop-keyed so tests (and reloads) that run fresh event loops get their own
# gate instead of sharing a semaphore bound to a dead loop.
_embedding_gate: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None


def _get_embedding_executor() -> ThreadPoolExecutor:
    global _EMBEDDING_EXECUTOR
    if _EMBEDDING_EXECUTOR is None:
        _EMBEDDING_EXECUTOR = ThreadPoolExecutor(
            max_workers=settings.AI_EMBEDDING_MAX_WORKERS,
            thread_name_prefix="gemini-embedding",
        )
    return _EMBEDDING_EXECUTOR


def shutdown_embedding_executor() -> None:
    """Tear down the embedding executor (registered in main.lifespan).

    cancel_futures drops queued-but-unstarted calls; a call already inside
    the sync SDK cannot be cancelled, so wait=False lets shutdown proceed
    while that thread finishes in the background.
    """
    global _EMBEDDING_EXECUTOR
    if _EMBEDDING_EXECUTOR is not None:
        _EMBEDDING_EXECUTOR.shutdown(wait=False, cancel_futures=True)
        _EMBEDDING_EXECUTOR = None


def _get_admission_gate() -> asyncio.Semaphore:
    global _embedding_gate
    loop = asyncio.get_running_loop()
    if _embedding_gate is None or _embedding_gate[0] is not loop:
        _embedding_gate = (loop, asyncio.Semaphore(settings.AI_EMBEDDING_MAX_WORKERS * 2))
    return _embedding_gate[1]


# ============================================================================
# TEXT EMBEDDINGS (for Pinecone recommendations)
# ============================================================================


class EmbeddingService:
    """Generate text embeddings using Gemini Embeddings.

    Used for:
    - Item similarity matching
    - Outfit recommendations
    - Search functionality
    """

    @staticmethod
    async def generate_embedding(text: str) -> List[float]:
        """Generate an embedding vector for the given text.

        Args:
            text: Text to embed

        Returns:
            List of float values (dimension controlled by `PINECONE_DIMENSION`)

        Raises:
            AIServiceError: If client not configured or embedding generation fails
        """
        if _client is None:
            logger.error(
                "AI client not initialized",
                text_length=len(text),
            )
            raise AIServiceError("AI service not configured. AI_GEMINI_API_KEY is required.")

        try:
            # The google-genai module-level client is the SYNC client; the
            # blocking embed_content call must never run on the event loop
            # (it would stall every other coroutine for the request duration).
            # asyncio.wait_for bounds the awaited call: the SDK retries
            # 429/5xx with internal backoff, so a stalled provider call can
            # hold its worker thread for minutes — well past every client's
            # request timeout. TimeoutError is re-raised as AIServiceError
            # below, which callers already degrade on (e.g.
            # /items/check-duplicates falls back to text matching) — bounded
            # failure instead of a hung request. The dedicated executor keeps
            # those stalled workers away from unrelated to_thread work.
            loop = asyncio.get_running_loop()
            # Admission gate first: excess submissions wait here without
            # occupying worker threads or consuming the timeout budget, so
            # the deadline below covers actual Gemini execution only.
            async with _get_admission_gate():
                result = await asyncio.wait_for(
                    loop.run_in_executor(
                        _get_embedding_executor(),
                        partial(
                            _client.models.embed_content,
                            model=settings.AI_GEMINI_EMBEDDING_MODEL,
                            contents=text,
                            config=types.EmbedContentConfig(
                                task_type="RETRIEVAL_DOCUMENT",
                                output_dimensionality=settings.PINECONE_DIMENSION,
                            ),
                        ),
                    ),
                    timeout=settings.AI_EMBEDDING_TIMEOUT_S,
                )

            embeddings = getattr(result, "embeddings", None) or []
            if embeddings and getattr(embeddings[0], "values", None) is not None:
                logger.debug(
                    "Generated embedding",
                    text_length=len(text),
                    embedding_dimension=len(embeddings[0].values),
                )
                return list(embeddings[0].values)

            logger.error(
                "Embedding response missing values",
                text_length=len(text),
                embeddings_count=len(embeddings),
            )
            raise AIServiceError("Failed to generate embedding: empty response from AI service")

        except AIServiceError:
            raise
        except Exception as e:
            logger.error(
                "Failed to generate embedding",
                text_length=len(text),
                error=str(e),
            )
            raise AIServiceError(f"Failed to generate embedding: {str(e)}")

    @staticmethod
    async def generate_item_embedding(item: Dict[str, Any]) -> List[float]:
        """Generate embedding for an item's combined attributes.

        Combines name, category, colors, brand, tags, and material
        into a single embedding vector for similarity matching.

        Language-free by design: the text is canonical English (see
        docs/BACKEND.md → "Language contract"), and the vector is stored against
        the item's row id. Embedding the same wardrobe in a second language
        would put one user's items in two unrelated vector spaces, so nothing
        here may ever read the request language.

        Args:
            item: Item dict with name, category, colors, brand, etc.

        Returns:
            Embedding vector

        Raises:
            AIServiceError: If embedding generation fails
        """
        # Combine item attributes for embedding
        parts = [
            item.get("name", ""),
            item.get("category", ""),
            item.get("sub_category", ""),
            " ".join(item.get("colors") or []),
            item.get("brand", ""),
            " ".join(item.get("tags") or []),
            item.get("material", ""),
        ]

        text = " ".join(p for p in parts if p)

        if not text.strip():
            logger.error(
                "Cannot generate embedding for empty item",
                item_id=item.get("id"),
            )
            raise AIServiceError("Cannot generate embedding: item has no text content")

        return await EmbeddingService.generate_embedding(text)

    @staticmethod
    async def batch_generate_embeddings(
        texts: List[str],
    ) -> List[List[float]]:
        """Generate embeddings for multiple texts in parallel.

        Args:
            texts: List of texts to embed

        Returns:
            List of embedding vectors

        Raises:
            AIServiceError: If any embedding generation fails
        """
        if not texts:
            return []

        # Process all embeddings in parallel with retry. Only retryable
        # AIServiceError opts into backoff: (AIServiceError, Exception)
        # collapsed to (Exception,) and retried PERMANENT failures 3x.
        results = await parallel_with_retry(
            texts,
            lambda text, _: EmbeddingService.generate_embedding(text),
            max_retries=3,
            initial_delay=1.0,
            backoff_factor=2.0,
            retryable_exceptions=(AIServiceError,),
            should_retry=is_retryable_error,
        )

        # Check for failures
        failed_indices = [r.index for r in results if not r.success]
        if failed_indices:
            first_error = next(r.error for r in results if not r.success)
            logger.error(
                "Failed to generate embeddings in batch",
                failed_indices=failed_indices,
                first_error=str(first_error),
            )
            raise AIServiceError(
                f"Failed to generate embeddings for indices {failed_indices}: {first_error}"
            )

        embeddings = [r.data for r in results]

        logger.info(
            "Generated batch embeddings in parallel",
            count=len(embeddings),
        )

        return embeddings


# ============================================================================
# SERVICE EXPORTS
# ============================================================================


class AIService:
    """Main AI service interface.

    Note: Item extraction and outfit generation are handled server-side
    via the AI Provider Service. This legacy service focuses on embeddings.

    @see https://docs.fitcheck.ai/technical/architecture
    """

    # Embedding services (kept on server for Pinecone integration)
    generate_embedding = EmbeddingService.generate_embedding
    generate_item_embedding = EmbeddingService.generate_item_embedding
    batch_generate_embeddings = EmbeddingService.batch_generate_embeddings


# ============================================================================
# AI ROUTE QUERIES (moved from app/api/v1/ai.py)
# ============================================================================
#
# Each function holds one Supabase chain that used to sit inline in a route.
# Chains, filters, wrappers, and their order are unchanged. Routes keep the
# request parsing, quota checks, provider calls, and response shaping.


async def fetch_extraction_avatar_row(db: Client, user_id: str):
    """Read avatar_url for the extraction avatar helper (ai.py _fetch_user_avatar_base64)."""
    return await asyncio.to_thread(db.table("users").select("avatar_url").eq("id", user_id).maybe_single().execute)


async def fetch_outfit_avatar_row(db: Client, user_id: str):
    """Read avatar_url for generate_outfit when include_user_face is set."""
    return await asyncio.to_thread(db.table("users").select("avatar_url").eq("id", user_id).maybe_single().execute)


async def fetch_try_on_avatar_row(db: Client, user_id: str):
    """Read avatar_url for generate_try_on (ai.py step 1)."""
    return await asyncio.to_thread(db.table("users").select("avatar_url").eq("id", user_id).maybe_single().execute)
