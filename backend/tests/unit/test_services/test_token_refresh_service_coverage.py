"""Coverage-completing tests for token_refresh_service.

Sibling to test_token_refresh_service.py: a follower whose in-flight refresh
finished with neither a result nor an error (AUTH_REFRESH_UNAVAILABLE).
"""

from unittest.mock import Mock

import pytest

from app.core.exceptions import ServiceError
from app.services import token_refresh_service as svc


@pytest.fixture(autouse=True)
def reset_state():
    svc._inflight_refreshes.clear()
    yield
    svc._inflight_refreshes.clear()


@pytest.mark.asyncio
async def test_waiter_raises_unavailable_when_inflight_completed_without_result():
    """An in-flight entry whose event fired but carries neither a result nor
    an error must not hang the follower or return a bare None."""
    client = Mock()
    token = "orphan-token"
    inflight = svc._InflightRefresh()
    inflight.event.set()  # completed, but no payload recorded
    svc._inflight_refreshes[svc._hash_token(token)] = inflight

    with pytest.raises(ServiceError) as exc_info:
        await svc.refresh_token_with_deduplication(client, token)

    assert exc_info.value.error_code == "AUTH_REFRESH_UNAVAILABLE"
    client.auth.refresh_session.assert_not_called()
