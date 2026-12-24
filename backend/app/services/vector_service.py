"""
Vector service for managing Pinecone vector database.
Handles item embeddings and similarity search.
"""

import asyncio
from typing import Optional, List, Dict, Any

from pinecone import Pinecone, ServerlessSpec
from app.core.config import settings
from app.core.exceptions import ServiceError
from app.core.logging_config import get_context_logger

logger = get_context_logger(__name__)


class VectorStoreError(ServiceError):
    """Raised when the vector store (Pinecone) is unreachable or fails.

    Maps to HTTP 503 via the ServiceError base, so callers can distinguish
    "store is down" from "no similar items found" (previously every failure
    was swallowed into an empty result list and returned as a 200).
    """

    error_code = "VECTOR_STORE_ERROR"

    def __init__(self, message: str = "Vector store unavailable"):
        super().__init__(message, "vector_store")


class VectorService:
    """Service for interacting with Pinecone vector database."""

    def __init__(self):
        """Initialize Pinecone client."""
        self._pc = None
        self._index = None

    @property
    def pc(self) -> Pinecone:
        """Get or create Pinecone client."""
        if self._pc is None:
            self._pc = Pinecone(api_key=settings.PINECONE_API_KEY)
        return self._pc

    @property
    def index(self):
        """Get or create Pinecone index."""
        if self._index is None:
            self._index = self.pc.Index(settings.PINECONE_INDEX_NAME)
        return self._index

    # ========================================================================
    # ITEM OPERATIONS
    # ========================================================================

    async def upsert_item(
        self,
        item_id: str,
        embedding: List[float],
        metadata: Dict[str, Any]
    ) -> bool:
        """Add or update an item's embedding in Pinecone.

        Args:
            item_id: Unique item identifier
            embedding: 768-dim vector from Gemini embeddings
            metadata: Item attributes for filtering

        Returns:
            True if successful
        """
        try:
            await asyncio.to_thread(
                self.index.upsert,
                vectors=[(
                    item_id,
                    embedding,
                    self._prepare_metadata(metadata)
                )]
            )
            logger.debug(f"Upserted embedding for item {item_id}")
            return True

        except Exception as e:
            logger.error(f"Error upserting item {item_id}: {str(e)}")
            return False

    async def delete_item(self, item_id: str) -> bool:
        """Delete an item's embedding from Pinecone.

        Args:
            item_id: Item to delete

        Returns:
            True if successful
        """
        try:
            await asyncio.to_thread(self.index.delete, ids=[item_id])
            logger.debug(f"Deleted embedding for item {item_id}")
            return True

        except Exception as e:
            logger.error(f"Error deleting item {item_id}: {str(e)}")
            return False

    async def batch_delete(self, item_ids: List[str]) -> int:
        """Delete multiple items' embeddings.

        Args:
            item_ids: Items to delete

        Returns:
            Number of successfully deleted items
        """
        if not item_ids:
            return 0

        try:
            await asyncio.to_thread(self.index.delete, ids=item_ids)
            logger.info(f"Deleted {len(item_ids)} embeddings")
            return len(item_ids)

        except Exception as e:
            logger.error(f"Error in batch delete: {str(e)}")
            return 0

    async def delete_user_items(self, user_id: str) -> int:
        """Delete all embeddings for a user.

        Args:
            user_id: User whose items to delete

        Returns:
            Number of deleted items
        """
        try:
            # Query for all items with this user_id
            results = await asyncio.to_thread(
                self.index.query,
                vector=[0.0] * settings.PINECONE_DIMENSION,
                filter={"user_id": {"$eq": user_id}},
                top_k=10000,
                include_metadata=False
            )

            item_ids = [match.id for match in results.matches]

            if item_ids:
                await self.batch_delete(item_ids)
                return len(item_ids)

            return 0

        except Exception as e:
            logger.error(f"Error deleting user items: {str(e)}")
            return 0

    # ========================================================================
    # SEARCH OPERATIONS
    # ========================================================================

    async def find_similar(
        self,
        embedding: List[float],
        user_id: Optional[str] = None,
        category: Optional[str] = None,
        colors: Optional[List[str]] = None,
        exclude_item_ids: Optional[List[str]] = None,
        top_k: int = 10,
        min_score: float = 0.0
    ) -> List[Dict[str, Any]]:
        """Find similar items by vector similarity.

        Args:
            embedding: Query vector
            user_id: Filter to specific user's items
            category: Filter by category
            colors: Filter by colors (items must have at least one)
            exclude_item_ids: Items to exclude from results
            top_k: Maximum results
            min_score: Minimum similarity score (0-1)

        Returns:
            List of similar items with scores

        Raises:
            VectorStoreError: If the store query fails. Previously every
                exception was swallowed into an empty result list, which made
                a store outage look identical to "no matches" (200 with 0
                results) and silently truncated recommendation quality.
        """
        try:
            # Build filter
            filter_dict = {}

            if user_id:
                filter_dict["user_id"] = {"$eq": user_id}

            if category:
                filter_dict["category"] = {"$eq": category}

            if colors:
                filter_dict["colors"] = {"$in": colors}

            # A3-09: the 2x fetch window is filtered by exclusions/min_score
            # before truncation, so a wardrobe with many exclusions silently
            # under-filled. Widen the window in steps when the filtered
            # result is still short AND the raw query was itself truncated
            # (raw matches == window) — once the store returns fewer matches
            # than requested there is nothing more to find. A larger window
            # is a superset of a smaller one in the store's ordering, so the
            # last iteration's filtered list is authoritative.
            window = top_k * 2
            items: List[Dict[str, Any]] = []
            while True:
                results = await asyncio.to_thread(
                    self.index.query,
                    vector=embedding,
                    filter=filter_dict if filter_dict else None,
                    top_k=window,
                    include_metadata=True,
                )

                items = []
                for match in results.matches:
                    if exclude_item_ids and match.id in exclude_item_ids:
                        continue

                    if match.score < min_score:
                        continue

                    items.append({
                        "item_id": match.id,
                        "score": match.score,
                        "metadata": match.metadata or {}
                    })

                if (
                    len(items) >= top_k
                    or len(results.matches) < window
                    or window >= 10000
                ):
                    break
                window *= 2

            return items[:top_k]

        except VectorStoreError:
            raise
        except Exception as e:
            logger.error(f"Error finding similar items: {str(e)}")
            raise VectorStoreError(f"Failed to query vector store: {str(e)}") from e

    # ========================================================================
    # INDEX MANAGEMENT
    # ========================================================================

    def create_index(self) -> bool:
        """Create the Pinecone index if it doesn't exist.

        Returns:
            True if index exists or was created
        """
        try:
            existing_indexes = [idx.name for idx in self.pc.list_indexes()]

            if settings.PINECONE_INDEX_NAME in existing_indexes:
                logger.info(f"Index {settings.PINECONE_INDEX_NAME} already exists")
                return True

            # Create new index
            self.pc.create_index(
                name=settings.PINECONE_INDEX_NAME,
                dimension=settings.PINECONE_DIMENSION,
                metric="cosine",
                spec=ServerlessSpec(
                    cloud="aws",
                    region="us-east-1"  # Or your preferred region
                )
            )

            logger.info(f"Created index {settings.PINECONE_INDEX_NAME}")
            return True

        except Exception as e:
            logger.error(f"Error creating index: {str(e)}")
            return False

    # ========================================================================
    # UTILITY METHODS
    # ========================================================================

    @staticmethod
    def _prepare_metadata(metadata: Dict[str, Any]) -> Dict[str, Any]:
        """Prepare metadata for Pinecone (handle unsupported types).

        Pinecone metadata only supports: str, int, float, bool, List[str]
        """
        cleaned = {}

        for key, value in metadata.items():
            if value is None:
                continue

            if isinstance(value, (str, int, float, bool)):
                cleaned[key] = value
            elif isinstance(value, list):
                # Convert to list of strings
                cleaned[key] = [str(v) for v in value if v is not None]
            else:
                # Convert other types to string
                cleaned[key] = str(value)

        return cleaned


# Singleton instance
_vector_service: Optional[VectorService] = None


def get_vector_service() -> VectorService:
    """Get the singleton VectorService instance."""
    global _vector_service
    if _vector_service is None:
        _vector_service = VectorService()
    return _vector_service
