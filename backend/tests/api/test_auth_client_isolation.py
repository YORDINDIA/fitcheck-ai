"""One user's Supabase session must never reach another user's auth call.

These tests run the REAL supabase-py client over a fake GoTrue/PostgREST
``httpx.MockTransport``. A ``Mock`` anon client cannot see this class of bug,
because the leak lives in the session state the SDK keeps on its client.
"""

from __future__ import annotations

import json
import threading
from typing import Any, Dict, List

import httpx
import pytest
import pytest_asyncio
from hypothesis import given, settings as hypothesis_settings, strategies as st

from app.api.v1 import auth as auth_module
from app.core.config import settings
from app.db import connection
from app.db.connection import SupabaseDB, get_anon_db
from tests.utils.auth_helpers import make_hs256_token

ANON = f"Bearer {settings.SUPABASE_PUBLISHABLE_KEY}"
NEW_PASSWORD = "N3w!Password"


def _user(name: str) -> Dict[str, Any]:
    return {
        "id": f"id-{name}",
        "aud": "authenticated",
        "email": f"{name}@example.com",
        "app_metadata": {},
        "user_metadata": {},
        "email_confirmed_at": "2026-01-01T00:00:00Z",
        "created_at": "2026-01-01T00:00:00Z",
    }


def _access(name: str) -> str:
    return make_hs256_token(sub=f"id-{name}", email=f"{name}@example.com")


class FakeSupabase:
    """Records every request; answers as GoTrue/PostgREST would."""

    def __init__(self) -> None:
        self.requests: List[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        if path.startswith("/rest/"):
            return httpx.Response(200, json=[])
        if path.endswith("/logout"):
            return httpx.Response(204)
        if path.endswith("/recover"):
            return httpx.Response(200, json={})
        if path.endswith("/user"):
            return httpx.Response(200, json=_user(self.bearer_name(request)))
        if body.get("refresh_token"):
            name = body["refresh_token"].removeprefix("rt-")
        elif body.get("token"):
            name = body["token"].removeprefix("otp-")
        else:
            name = body["email"].split("@")[0]
        # GoTrue sits behind a proxy that sets cookies; none may be replayed.
        return httpx.Response(
            200,
            headers={"set-cookie": f"sb-access-token={name}; Path=/"},
            json={
                "access_token": _access(name),
                "refresh_token": f"rt-{name}",
                "token_type": "bearer",
                "expires_in": 3600,
                "user": _user(name),
            },
        )

    @staticmethod
    def bearer_name(request: httpx.Request) -> str:
        from jose import jwt

        token = request.headers["Authorization"].removeprefix("Bearer ")
        return jwt.get_unverified_claims(token)["sub"].removeprefix("id-")

    def to(self, suffix: str) -> List[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith(suffix)]


def _install(monkeypatch) -> FakeSupabase:
    fake = FakeSupabase()
    build = connection._build_http_client

    def build_with_fake_network() -> httpx.Client:
        client = build()
        client._transport = httpx.MockTransport(fake)
        client._mounts = {}
        return client

    monkeypatch.setattr(connection, "_build_http_client", build_with_fake_network)
    return fake


@pytest.fixture
def supabase(monkeypatch):
    SupabaseDB.reset()
    yield _install(monkeypatch)
    SupabaseDB.reset()


@pytest_asyncio.fixture
async def logged_in(supabase, async_client, db, monkeypatch):
    """User ada has just logged in through the real route."""
    monkeypatch.setattr(auth_module, "_schema_confirmed_ready", True)
    response = await async_client.post(
        "/api/v1/auth/login", json={"email": "ada@example.com", "password": "pw"}
    )
    assert response.status_code == 200, response.text
    return supabase


@pytest.mark.asyncio
async def test_tokenless_logout_cannot_revoke_the_last_login(logged_in, async_client):
    response = await async_client.post("/api/v1/auth/logout")

    assert response.status_code == 204
    assert logged_in.to("/logout") == []


@pytest.mark.asyncio
async def test_login_leaves_no_session_authorization_or_timer(logged_in):
    client = await get_anon_db()

    assert client.auth.get_session() is None
    assert client.auth._refresh_token_timer is None
    client.table("items").select("id").execute()
    assert logged_in.requests[-1].headers["Authorization"] == ANON
    assert not [t for t in threading.enumerate() if isinstance(t, threading.Timer) and "refresh" in t.function.__name__]


@pytest.mark.asyncio
async def test_password_update_targets_its_own_recovery_session(supabase):
    ada, bob = await get_anon_db(), await get_anon_db()

    ada.auth.set_session(_access("ada"), "rt-ada")
    bob.auth.refresh_session("rt-bob")  # runs in a worker thread in production
    ada.auth.update_user({"password": NEW_PASSWORD})

    (update,) = [r for r in supabase.to("/user") if r.method == "PUT"]
    assert supabase.bearer_name(update) == "ada"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "recovery",
    [{"access_token": _access("ada"), "refresh_token": "rt-ada"}, {"token": "otp-ada"}],
    ids=["link", "otp"],
)
async def test_confirm_reset_updates_and_revokes_only_that_user(supabase, async_client, recovery):
    response = await async_client.post(
        "/api/v1/auth/confirm-reset-password", json={**recovery, "new_password": NEW_PASSWORD}
    )

    assert response.status_code == 200, response.text
    (update,) = [r for r in supabase.to("/user") if r.method == "PUT"]
    (revoke,) = supabase.to("/logout")
    assert supabase.bearer_name(update) == supabase.bearer_name(revoke) == "ada"
    assert revoke.url.params["scope"] == "global"


@pytest.mark.asyncio
async def test_confirm_reset_with_an_expired_link_revokes_the_refreshed_session(
    supabase, async_client
):
    expired = make_hs256_token(sub="id-ada", exp_delta_seconds=-60)
    response = await async_client.post(
        "/api/v1/auth/confirm-reset-password",
        json={"access_token": expired, "refresh_token": "rt-ada", "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 200, response.text
    (revoke,) = supabase.to("/logout")
    assert revoke.headers["Authorization"] != f"Bearer {expired}"
    assert supabase.bearer_name(revoke) == "ada"


@pytest.mark.asyncio
async def test_reset_email_carries_the_redirect(supabase, async_client):
    await async_client.post("/api/v1/auth/reset-password", json={"email": "ada@example.com"})

    (recover,) = supabase.to("/recover")
    assert recover.url.params["redirect_to"] == (
        f"{settings.FRONTEND_URL.rstrip('/')}/auth/reset-password"
    )


@pytest.mark.asyncio
async def test_register_reports_the_computed_email_verified(
    supabase, async_client, db, monkeypatch
):
    monkeypatch.setattr(auth_module, "_schema_confirmed_ready", True)
    response = await async_client.post(
        "/api/v1/auth/register", json={"email": "ada@example.com", "password": "Str0ng!Pass"}
    )

    assert response.status_code == 201, response.text
    assert db.rows["users"][0]["email_verified"] is True
    assert response.json()["data"]["user"]["email_verified"] is True


# Every auth flow a request can run: how it opens a session, then what it does.
_OPENERS = {
    "sign_up": lambda c, n: c.auth.sign_up({"email": f"{n}@example.com", "password": "pw"}),
    "sign_in": lambda c, n: c.auth.sign_in_with_password(
        {"email": f"{n}@example.com", "password": "pw"}
    ),
    "set_session": lambda c, n: c.auth.set_session(_access(n), f"rt-{n}"),
    "verify_otp": lambda c, n: c.auth.verify_otp({"token": f"otp-{n}", "type": "recovery"}),
    "refresh": lambda c, n: c.auth.refresh_session(f"rt-{n}"),
}


@hypothesis_settings(max_examples=60, deadline=None)
@given(
    openers=st.tuples(st.sampled_from(sorted(_OPENERS)), st.sampled_from(sorted(_OPENERS))),
    schedule=st.permutations([0] * 4 + [1] * 4),
)
def test_interleaved_users_only_ever_send_their_own_token(openers, schedule):
    """Any interleaving of two users' auth flows stays separated."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        SupabaseDB.reset()
        fake = _install(monkeypatch)
        names = ("ada", "bob")
        clients = [SupabaseDB.get_auth_client() for _ in names]
        steps = [
            [
                _OPENERS[openers[i]],
                lambda c, n: c.table("items").select("id").execute(),
                lambda c, n: c.auth.update_user({"password": NEW_PASSWORD}),
                lambda c, n: c.auth.sign_out(),
            ]
            for i in (0, 1)
        ]
        for who in schedule:
            before = len(fake.requests)
            steps[who].pop(0)(clients[who], names[who])
            for request in fake.requests[before:]:
                assert "cookie" not in request.headers
                assert request.headers["Authorization"] == ANON or (
                    fake.bearer_name(request) == names[who]
                )
        assert [fake.bearer_name(r) for r in fake.to("/logout")].count("ada") == 1
        assert [fake.bearer_name(r) for r in fake.to("/logout")].count("bob") == 1
        assert all(c.auth.get_session() is None for c in clients)
        SupabaseDB.reset()
