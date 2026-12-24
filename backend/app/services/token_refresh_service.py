"""
Token Refresh Service with Deduplication

Prevents "Invalid Refresh Token: Already Used" errors by coordinating concurrent
refresh token requests. Uses per-token in-flight coordination so only one
Supabase refresh call is made for simultaneous requests with the same token.

Architecture:
- Per-token in-flight state (not global): different tokens refresh concurrently
- First request creates in-flight state → calls Supabase
- Concurrent requests await same in-flight result (no second refresh call)
- No long-lived token cache (preserves one-time refresh-token semantics)
- 20-second lock timeout prevents deadlocks; on timeout the follower
  re-checks the in-flight entry once so a leader that finished right at the
  boundary is never mis-reported as a timeout ("already used" dead-end).

Follows existing pattern from app/core/ip_rate_limit.py.
"""

import asyncio
import hashlib
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, get_args
from supabase import Client
from supabase_auth.errors import AuthApiError, AuthSessionMissingError, ErrorCode

from app.core.logging_config import get_context_logger
from app.core.exceptions import AuthenticationError, FitCheckException, ServiceError

logger = get_context_logger(__name__)

# Configuration
LOCK_TIMEOUT_SECONDS = 20  # Max time to wait for in-flight refresh completion

# In-memory storage
# Legacy placeholders kept for backward-compatible imports in tests.
_locks: Dict[str, asyncio.Lock] = {}
_token_cache: Dict[str, Any] = {}


@dataclass
class _InflightRefresh:
    """Holds result/error for waiters while a refresh is in progress."""
    event: asyncio.Event = field(default_factory=asyncio.Event)
    result: Optional[Dict[str, Any]] = None
    error: Optional[FitCheckException] = None


_inflight_refreshes: Dict[str, _InflightRefresh] = {}
_inflight_lock = asyncio.Lock()


def _hash_token(token: str) -> str:
    """
    Create a SHA256 hash of the refresh token for cache/lock keys.

    Never log or store the actual token - only its hash.
    """
    return hashlib.sha256(token.encode()).hexdigest()[:16]  # First 16 chars sufficient


def _refresh_unavailable() -> ServiceError:
    return ServiceError(
        "Could not refresh the session right now. Please try again.",
        error_code="AUTH_REFRESH_UNAVAILABLE",
    )


# Codes that say this token, its session or its user is finished. Some are newer
# than the ErrorCode list of the installed supabase_auth.
_TOKEN_VERDICTS = frozenset({
    "refresh_token_not_found",
    "refresh_token_already_used",
    "session_not_found",
    "session_expired",
    "user_not_found",
    "user_banned",
    "validation_failed",
    "invalid_credentials",
})


def _is_token_rejection(error: Exception) -> bool:
    """True only when Supabase judged the token itself.

    Clients drop the session on 401, so an outage, a rate limit, a contended
    refresh (409) or a refusal of our own API key must not look like a
    rejection.
    """
    if not isinstance(error, AuthApiError):
        return isinstance(error, AuthSessionMissingError)
    if error.status in (408, 409, 429) or error.status >= 500:
        return False
    if error.code in _TOKEN_VERDICTS:
        return True
    # supabase_auth passes on code None (older servers) and codes it does not
    # list. The refresh token is the only input that varies, so a 400 or 403
    # like that counts as a verdict: otherwise a dead token would be retried
    # for ever. A listed code names some other cause, and an uncoded 401 is the
    # API gateway refusing the project key.
    return error.status in (400, 403) and error.code not in get_args(ErrorCode)


async def _get_or_create_inflight(token_hash: str) -> tuple[_InflightRefresh, bool]:
    """Get existing in-flight state or create it for the request leader."""
    async with _inflight_lock:
        existing = _inflight_refreshes.get(token_hash)
        if existing is not None:
            return existing, False

        created = _InflightRefresh()
        _inflight_refreshes[token_hash] = created
        return created, True


async def _await_inflight(token_hash: str, inflight: _InflightRefresh) -> Dict[str, Any]:
    """Wait for in-flight refresh result produced by another request."""
    try:
        await asyncio.wait_for(inflight.event.wait(), timeout=LOCK_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as exc:
        # A leader that finished right at the timeout boundary may have set
        # the event and popped the registry entry before this follower's
        # wait_for cancellation won the wake-up race. Re-check ONCE before
        # giving up: the in-flight object we hold is the same object the
        # leader populated, so an already-completed refresh must return its
        # tokens instead of dead-ending the follower with
        # AUTH_REFRESH_TIMEOUT (which leaves the client retrying an
        # already-used refresh token forever).
        if inflight.event.is_set():
            if inflight.error is not None:
                raise inflight.error
            if inflight.result is not None:
                return inflight.result
        # The registry may hold a NEW in-flight entry (the previous leader
        # finished and a new leader started for the same token). Check it
        # once; only raise the timeout when nothing completed.
        async with _inflight_lock:
            current = _inflight_refreshes.get(token_hash)
        if current is not None and current is not inflight and current.event.is_set():
            if current.error is not None:
                raise current.error
            if current.result is not None:
                return current.result
        logger.error(
            f"Wait timeout ({LOCK_TIMEOUT_SECONDS}s) for in-flight token refresh",
            extra={"token_hash": token_hash},
        )
        raise ServiceError(
            "Token refresh is taking too long. Please try again.",
            error_code="AUTH_REFRESH_TIMEOUT",
        ) from exc

    if inflight.error is not None:
        raise inflight.error
    if inflight.result is None:
        # The leader's request was cancelled before Supabase answered.
        raise _refresh_unavailable()
    return inflight.result


async def refresh_token_with_deduplication(
    supabase_client: Client,
    refresh_token: str,
) -> Dict[str, Any]:
    """
    Refresh access token with deduplication for concurrent requests.

    Key behavior:
    - First concurrent request for a token becomes leader and calls Supabase
    - Other concurrent requests for the same token await leader result
    - Different tokens process concurrently

    Args:
        supabase_client: Supabase client (anon client with publishable key)
        refresh_token: The refresh token to use

    Returns:
        Dict with:
            - access_token: New access token
            - refresh_token: New refresh token
            - user: User info (id, email)

    Raises:
        AuthenticationError: Supabase rejected the token
        ServiceError: Supabase gave no verdict (outage, rate limit, timeout);
            the same token may be tried again
    """
    # Hash token for cache/lock key (never log actual token)
    token_hash = _hash_token(refresh_token)
    inflight, is_leader = await _get_or_create_inflight(token_hash)

    # Followers wait for the request leader's result.
    if not is_leader:
        return await _await_inflight(token_hash, inflight)

    try:
        logger.info(
            "Refreshing token (in-flight leader)",
            extra={"token_hash": token_hash},
        )
        auth_response = await asyncio.to_thread(
            supabase_client.auth.refresh_session,
            refresh_token,
        )

        if auth_response.session is None:
            raise AuthenticationError(
                "Invalid or expired refresh token",
                error_code="AUTH_TOKEN_EXPIRED",
            )

        session = auth_response.session
        user = auth_response.user
        response_data = {
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
            "user": {
                "id": user.id,
                "email": user.email,
            },
        }
        inflight.result = response_data

        logger.info(
            "Token refreshed successfully",
            extra={
                "user_id": user.id,
                "token_hash": token_hash,
            },
        )
        return response_data
    except AuthenticationError as auth_error:
        inflight.error = auth_error
        raise
    except Exception as e:
        rejected = _is_token_rejection(e)
        (logger.warning if rejected else logger.error)(
            "Refresh token rejected" if rejected else "Token refresh unavailable",
            extra={"token_hash": token_hash, "error": str(e)[:300], "error_type": type(e).__name__},
        )
        inflight.error = (
            AuthenticationError("Failed to refresh token", error_code="AUTH_REFRESH_FAILED")
            if rejected
            else _refresh_unavailable()
        )
        raise inflight.error from e
    finally:
        # Also on cancellation, so waiters are not left to time out.
        inflight.event.set()
        async with _inflight_lock:
            current = _inflight_refreshes.get(token_hash)
            if current is inflight:
                _inflight_refreshes.pop(token_hash, None)


async def clear_token_cache(refresh_token: str) -> None:
    """
    Clear in-flight refresh state for a token (e.g., on logout).

    Args:
        refresh_token: The refresh token whose in-flight state should be cleared
    """
    token_hash = _hash_token(refresh_token)
    async with _inflight_lock:
        inflight = _inflight_refreshes.pop(token_hash, None)

    if inflight and not inflight.event.is_set():
        inflight.error = AuthenticationError(
            "Token refresh was cancelled",
            error_code="AUTH_REFRESH_CANCELLED",
        )
        inflight.event.set()
    logger.debug(
        "Cleared in-flight token state",
        extra={"token_hash": token_hash},
    )


def get_cache_stats() -> Dict[str, Any]:
    """
    Get cache statistics for monitoring/debugging.

    Returns:
        Dict with cache/in-flight counters.
    """
    return {
        "cache_size": 0,
        "lock_count": len(_inflight_refreshes),
        "inflight_count": len(_inflight_refreshes),
    }
