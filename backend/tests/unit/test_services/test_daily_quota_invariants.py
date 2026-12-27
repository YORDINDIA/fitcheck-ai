"""Daily AI quota: usage stays within [0, limit] and a refund counts once.

A request that never left the process is safe to send again; one that lost its
response is not, because the database may have applied it.

The database side is a small model of migrations 024/046
(``reserve_ai_usage`` / ``release_ai_usage``). It can commit an RPC and then
lose the response, and it can run another request between a read and the
write that follows it. Those two moments are where the counters used to drift.
"""

from __future__ import annotations

import asyncio
import functools
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

import httpx
import pytest
from postgrest.exceptions import APIError
from hypothesis import settings as hypothesis_settings, strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)

from app.core.exceptions import AIServiceError
from app.db.connection import SupabaseDB
from app.services import ai_settings_service as quota
from app.services.ai_settings_service import AISettingsService
from tests.utils.fake_db import FakeBuilder, FakeDB, FakeResult

USER = "u1"
OPERATIONS = ("extraction", "generation", "embedding")


class _RacingBuilder(FakeBuilder):
    def execute(self):
        result = super().execute()
        if self._table == "user_ai_settings" and self._mode is None:
            if isinstance(getattr(result, "data", None), list):
                result = FakeResult([dict(row) for row in result.data], result.count)
            race, self._db.after_next_select = self._db.after_next_select, None
            if race:
                race()
        return result


class QuotaDB(FakeDB):
    """FakeDB plus the two quota RPCs and a database clock."""

    def __init__(self, today: date, override: Optional[int] = None):
        super().__init__(rows={"users": [{"id": USER, "custom_daily_quota": override}]})
        self.today = today
        self.lose_next_response = False
        self.next_rpc_error: Optional[Exception] = None  # raised before the RPC is applied
        self.after_next_select: Optional[Callable[[], Any]] = None

    def table(self, name):
        return _RacingBuilder(self, name)

    @property
    def row(self) -> Optional[Dict[str, Any]]:
        return next(iter(self.rows.get("user_ai_settings", [])), None)

    def used(self, operation: str) -> int:
        row = self.row
        if row is None or date.fromisoformat(row["last_reset_date"]) < self.today:
            return 0
        return row[f"daily_{operation}_count"]

    def reserve(self, operation: str, count: int, limit: int) -> bool:
        if self.row is None:
            self.rows["user_ai_settings"] = [
                {**quota._default_settings_row(USER), "last_reset_date": self.today.isoformat()}
            ]
        row = self.row
        if date.fromisoformat(row["last_reset_date"]) < self.today:
            row.update({f"daily_{op}_count": 0 for op in OPERATIONS})
            row["last_reset_date"] = self.today.isoformat()
        column = f"daily_{operation}_count"
        if row[column] + count > limit:
            return False
        row[column] += count
        return True

    def _execute_rpc(self, name, params):
        error, self.next_rpc_error = self.next_rpc_error, None
        if error is not None:
            raise error
        operation, count = params["p_operation"], params["p_count"]
        if name == "reserve_ai_usage":
            data: Any = self.reserve(operation, count, params["p_limit"])
        else:
            assert name == "release_ai_usage"
            column = f"daily_{operation}_count"
            self.row[column] = max(0, self.row[column] - count)
            data = True
        if self.lose_next_response:
            self.lose_next_response = False
            raise httpx.ReadError("response lost after commit")
        return FakeResult(data=data)


NOT_SENT = [
    RuntimeError("Cannot send a request, as the client has been closed."),
    httpx.ConnectError("refused"),
    httpx.ConnectTimeout("connect"),
    httpx.PoolTimeout("pool"),
]
MAYBE_APPLIED = [
    httpx.ReadError("read"),
    httpx.ReadTimeout("read"),
    httpx.RemoteProtocolError("Server disconnected"),
    httpx.WriteError("write"),
    APIError({"message": "bad gateway", "code": "502"}),
    RuntimeError("deque mutated during iteration"),
]


@pytest.fixture
def db(monkeypatch):
    fake = QuotaDB(date.today())
    monkeypatch.setattr(SupabaseDB, "rebuild_service_client", staticmethod(lambda stale=None: fake))
    return fake


@pytest.mark.asyncio
async def test_refund_is_applied_once_when_its_response_is_lost(db):
    db.reserve("generation", 10, 50)
    db.lose_next_response = True

    with pytest.raises(AIServiceError):
        await AISettingsService.release_usage(USER, "generation", db, count=3)

    assert db.used("generation") == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("error", NOT_SENT, ids=lambda e: type(e).__name__)
async def test_refund_that_never_left_the_process_is_sent_again(db, error):
    db.reserve("generation", 10, 50)
    db.next_rpc_error = error

    await AISettingsService.release_usage(USER, "generation", db, count=3)

    assert db.used("generation") == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("error", MAYBE_APPLIED, ids=lambda e: f"{type(e).__name__}-{e}"[:30])
async def test_refund_that_may_have_been_applied_is_sent_once(db, error):
    db.reserve("generation", 10, 50)
    db.next_rpc_error = error

    with pytest.raises(AIServiceError):
        await AISettingsService.release_usage(USER, "generation", db, count=3)

    assert [name for name, *_ in db.rpc_calls] == ["release_ai_usage"]


@pytest.mark.asyncio
async def test_job_holding_a_closed_client_refunds_through_the_current_one(db):
    db.reserve("generation", 10, 50)
    stale = QuotaDB(date.today())
    stale.next_rpc_error = NOT_SENT[0]

    await AISettingsService.release_usage(USER, "generation", stale, count=3)

    assert db.used("generation") == 7


@pytest.mark.asyncio
async def test_job_holding_a_closed_client_reserves_through_the_current_one(db):
    db.next_rpc_error = NOT_SENT[0]

    assert await AISettingsService.reserve_usage(USER, "generation", db, count=3) is True
    assert db.used("generation") == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("error", MAYBE_APPLIED, ids=lambda e: f"{type(e).__name__}-{e}"[:30])
async def test_reservation_that_may_have_been_applied_is_sent_once(db, error):
    db.next_rpc_error = error

    with pytest.raises(AIServiceError):
        await AISettingsService.reserve_usage(USER, "generation", db, count=3)

    assert [name for name, *_ in db.rpc_calls] == ["reserve_ai_usage"]


@pytest.mark.asyncio
async def test_daily_reset_keeps_a_reservation_made_after_the_read(db):
    db.reserve("extraction", 5, 50)
    db.row["last_reset_date"] = (db.today - timedelta(days=1)).isoformat()
    db.after_next_select = lambda: db.reserve("extraction", 48, 50)

    row = await AISettingsService.get_user_settings(USER, db)

    assert db.used("extraction") == 48
    assert row["daily_extraction_count"] == 48


@pytest.mark.asyncio
@pytest.mark.parametrize("read", ["get_user_settings", "ensure_ai_settings_row"])
async def test_provisioning_keeps_a_reservation_made_after_the_miss(db, read):
    db.after_next_select = lambda: db.reserve("extraction", 48, 50)

    await getattr(AISettingsService, read)(USER, db)

    assert db.used("extraction") == 48


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [None, 0, 5, 10_000])
async def test_usage_screen_shows_the_limit_that_enforcement_uses(monkeypatch, override):
    db = QuotaDB(date.today(), override)
    db.reserve("generation", 3, 10_000)

    stats = await AISettingsService.get_usage_stats(USER, db)

    for operation in OPERATIONS:
        enforced = await AISettingsService.check_rate_limit(USER, operation, db)
        assert stats["limits"][f"daily_{operation}s"] == enforced["limit"]
        assert stats["remaining"][f"{operation}s"] == enforced["remaining"]


class DailyQuotaMachine(RuleBasedStateMachine):
    """Random requests, lost responses, races and midnights against a model."""

    operations = st.sampled_from(OPERATIONS)

    @initialize(limit=st.integers(0, 12))
    def start(self, limit):
        self.limit = limit
        self.runner = asyncio.Runner()
        self.run = self.runner.run
        self.patch = pytest.MonkeyPatch()
        self.db = QuotaDB(date(2026, 1, 1), override=limit)
        self.patch.setattr(quota, "utc_today", lambda: self.db.today)
        self.patch.setattr(
            SupabaseDB, "rebuild_service_client", staticmethod(lambda stale=None: self.db)
        )
        self.patch.setattr(
            quota,
            "execute_with_reconnect",
            functools.partial(quota.execute_with_reconnect, backoff_seconds=0),
        )
        self.used = dict.fromkeys(OPERATIONS, 0)
        self.held: List[tuple] = []

    def teardown(self):
        if hasattr(self, "patch"):
            self.patch.undo()
            self.runner.close()

    def _reserve_model(self, operation, count) -> bool:
        if self.used[operation] + count > self.limit:
            return False
        self.used[operation] += count
        return True

    def _race(self, operation, count):
        if self.db.reserve(operation, count, self.limit):
            assert self._reserve_model(operation, count)
            self.held.append((operation, count))

    @rule(
        operation=operations,
        count=st.integers(1, 6),
        lost=st.booleans(),
        unsent=st.sampled_from([None, *NOT_SENT]),
    )
    def reserve(self, operation, count, lost, unsent):
        self.db.lose_next_response = lost
        self.db.next_rpc_error = unsent
        expected = self._reserve_model(operation, count)
        call = AISettingsService.reserve_usage(USER, operation, self.db, count)
        if lost:
            with pytest.raises(AIServiceError):
                self.run(call)
        else:
            assert self.run(call) is expected
            if expected:
                self.held.append((operation, count))

    @precondition(lambda self: self.held)
    @rule(data=st.data(), lost=st.booleans(), unsent=st.sampled_from([None, *NOT_SENT]))
    def refund(self, data, lost, unsent):
        operation, count = self.held.pop(data.draw(st.integers(0, len(self.held) - 1)))
        self.db.lose_next_response = lost
        self.db.next_rpc_error = unsent
        self.used[operation] -= count
        call = AISettingsService.release_usage(USER, operation, self.db, count)
        if lost:
            with pytest.raises(AIServiceError):
                self.run(call)
        else:
            self.run(call)

    @rule(operation=operations, count=st.integers(1, 6))
    def read_while_another_request_reserves(self, operation, count):
        self.db.after_next_select = lambda: self._race(operation, count)
        self.run(AISettingsService.get_user_settings(USER, self.db))

    @rule(operation=operations)
    def read_usage_screen(self, operation):
        stats = self.run(AISettingsService.get_usage_stats(USER, self.db))
        assert stats["daily"][f"{operation}s"] == self.used[operation]
        assert stats["remaining"][f"{operation}s"] == self.limit - self.used[operation]

    @rule(operation=operations, count=st.integers(1, 6))
    def first_read_after_midnight_races_a_reservation(self, operation, count):
        self.db.today += timedelta(days=1)
        self.used = dict.fromkeys(OPERATIONS, 0)
        self.held = []  # callers skip a refund once the reservation's day is over
        self.read_while_another_request_reserves(operation, count)

    @invariant()
    def counters_match_the_model(self):
        if hasattr(self, "db"):
            for operation in OPERATIONS:
                assert self.db.used(operation) == self.used[operation]
                assert 0 <= self.used[operation] <= self.limit


DailyQuotaMachine.TestCase.settings = hypothesis_settings(
    max_examples=25, stateful_step_count=15, deadline=None
)
TestDailyQuotaMachine = DailyQuotaMachine.TestCase
