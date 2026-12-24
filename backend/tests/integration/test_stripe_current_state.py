"""A signed Stripe event only says which subscription changed.

The row must follow what Stripe reports now, whatever the payload says and in
whatever order the events arrive.
"""
import asyncio
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from itertools import combinations_with_replacement, permutations, product
from unittest.mock import AsyncMock

import pytest
import stripe
from fastapi.testclient import TestClient

import app.main as main_module
from app.api.v1.deps import get_current_user, get_db
from app.core.config import settings
from app.models.subscription import PlanType
from app.services.subscription_service import SubscriptionService
from tests.utils.fake_db import FakeBuilder, FakeDB
from tests.utils.fake_stripe import (
    PRICE_SETTINGS,
    FakeStripeAccount,
    event_body,
    sdk,
    signature,
    subscription,
)

USER_ID = "11111111-1111-1111-1111-111111111111"
UPDATED = "customer.subscription.updated"
DELETED = "customer.subscription.deleted"
FAILED = "invoice.payment_failed"
NOW = time.time()


@pytest.fixture(autouse=True)
def _stripe_configuration(monkeypatch):
    for name, value in PRICE_SETTINGS.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(stripe, "api_key", None)


@pytest.fixture
def account(monkeypatch):
    return FakeStripeAccount(monkeypatch)


def _iso(offset_days: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=offset_days)).isoformat()


def _sub(sub_id="sub_a", price="price_pro_monthly", start=-10.0, end=20.0, status="active", **extra):
    return subscription(
        sub_id=sub_id,
        price=price,
        start=int(NOW + start * 86_400),
        end=int(NOW + end * 86_400),
        status=status,
        user_id=USER_ID,
        **extra,
    )


def _db(**row) -> FakeDB:
    return FakeDB(
        rows={
            "subscriptions": [
                {
                    "id": "33333333-3333-3333-3333-333333333333",
                    "user_id": USER_ID,
                    "plan_type": "free",
                    "status": "active",
                    "current_period_start": _iso(-400),
                    "current_period_end": None,
                    "trial_end": None,
                    "cancel_at_period_end": False,
                    "referral_credit_months": 0,
                    "billing_provider": "stripe",
                    "stripe_subscription_id": None,
                    **row,
                }
            ]
        }
    )


TRIAL = {
    "plan_type": "pro_monthly",
    "status": "trial",
    "current_period_start": _iso(-2),
    "current_period_end": _iso(88),
    "trial_end": _iso(88),
}


def _trial_end(days: float) -> int:
    return int(NOW + days * 86_400)


def _deliver(db, event_type, obj):
    if event_type == FAILED:
        obj = {"id": "in_1", "object": "invoice", "created": int(time.time()), "subscription": obj["id"]}
    _deliver.count += 1
    body = event_body(event_type, obj, f"evt_{_deliver.count}")
    app = main_module.app
    app.dependency_overrides[get_db] = lambda: db
    try:
        return TestClient(app, raise_server_exceptions=False).post(
            "/api/v1/subscription/webhook", content=body, headers={"stripe-signature": signature(body)}
        )
    finally:
        app.dependency_overrides.clear()


_deliver.count = 0


def _state(db):
    row = db.rows["subscriptions"][0]
    plan = SubscriptionService._response_from_row(row).plan_type.value
    return plan, row["status"], row.get("stripe_subscription_id")


def test_canceling_a_duplicate_keeps_the_other_paid_subscription(account):
    """Two checkout tabs were paid. No event follows for the one that stays."""
    db = _db()
    _deliver(db, UPDATED, account.put(_sub("sub_a", start=-10, end=20)))
    _deliver(db, UPDATED, account.put(_sub("sub_b", start=-5, end=25)))
    assert _state(db) == ("pro_monthly", "active", "sub_a")
    _deliver(db, DELETED, account.put(_sub("sub_a", start=-10, end=20, status="canceled")))
    assert _state(db) == ("pro_monthly", "active", "sub_b")


def test_late_event_of_an_ended_subscription_keeps_the_trial(account):
    active = _sub()
    account.put(_sub(status="canceled"))
    db = _db(**TRIAL)
    _deliver(db, UPDATED, active)
    assert _state(db) == ("pro_monthly", "trial", None)


@pytest.mark.parametrize(
    ("event_type", "late"),
    [
        (UPDATED, _sub(price="price_plus_monthly")),
        (UPDATED, _sub(status="past_due")),
        (FAILED, _sub()),
        (DELETED, _sub(status="canceled")),
    ],
    ids=["old-plan", "past-due", "payment-failed", "deleted"],
)
def test_late_event_of_the_same_period_changes_nothing(account, event_type, late):
    db = _db()
    _deliver(db, UPDATED, account.put(_sub()))
    _deliver(db, event_type, late)
    assert _state(db) == ("pro_monthly", "active", "sub_a")


def test_update_after_an_unrecorded_deletion_does_not_grant(account):
    active = _sub()
    ended = account.put(_sub(status="canceled"))
    db = _db()
    _deliver(db, DELETED, ended)
    _deliver(db, UPDATED, active)
    assert _state(db) == ("free", "active", None)


@pytest.mark.parametrize("ended", ["canceled", "incomplete_expired"])
def test_ended_subscription_on_the_row_does_not_block_a_new_one(account, ended):
    db = _db(plan_type="pro_monthly", status="cancelled", stripe_subscription_id="sub_a")
    account.put(_sub("sub_a", status=ended))
    _deliver(db, UPDATED, account.put(_sub("sub_b", start=0, end=30)))
    assert _state(db) == ("pro_monthly", "active", "sub_b")


def _checkout(db):
    app = main_module.app
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: {"id": USER_ID, "email": "a@example.com"}
    try:
        return TestClient(app, raise_server_exceptions=False).post(
            "/api/v1/subscription/checkout",
            json={"plan_type": "pro_monthly", "success_url": "/ok", "cancel_url": "/no"},
        )
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("ended", ["canceled", "incomplete_expired"])
def test_checkout_starts_anew_when_the_recorded_subscription_has_ended(account, monkeypatch, ended):
    db = _db(
        plan_type="pro_monthly",
        status="cancelled",
        stripe_subscription_id="sub_a",
        stripe_customer_id="cus_1",
    )
    account.put(_sub("sub_a", status=ended))
    session = {"id": "cs_1", "object": "checkout.session", "url": "https://checkout.stripe.com/cs_1"}
    monkeypatch.setattr(
        stripe.checkout.Session, "create", lambda **kwargs: sdk(stripe.checkout.Session, session)
    )
    response = _checkout(db)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["session_id"] == "cs_1"
    assert _state(db) == ("free", "active", None)


def test_checkout_changes_the_subscription_that_took_over_from_an_ended_one(account, monkeypatch):
    db = _db(
        plan_type="pro_monthly",
        stripe_subscription_id="sub_a",
        stripe_customer_id="cus_1",
        current_period_end=_iso(20),
    )
    account.put(_sub("sub_a", status="canceled"))
    account.put(_sub("sub_b", price="price_plus_monthly"))
    modified = []

    def modify(subscription_id, **changes):
        modified.append((subscription_id, changes["items"][0]["price"]))
        return sdk(stripe.Subscription, account.put(_sub(subscription_id)))

    monkeypatch.setattr(stripe.Subscription, "modify", modify)
    response = _checkout(db)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["updated"] is True
    assert modified == [("sub_b", "price_pro_monthly")]
    assert _state(db) == ("pro_monthly", "active", "sub_b")


def test_a_plan_change_that_stripe_made_is_not_reported_as_failed(account, monkeypatch):
    db = _db(
        plan_type="plus_monthly",
        stripe_subscription_id="sub_a",
        stripe_customer_id="cus_1",
        current_period_end=_iso(20),
    )
    account.put(_sub("sub_a", price="price_plus_monthly"))

    def offline(*args, **kwargs):
        raise stripe.error.APIConnectionError("offline")

    def modify(subscription_id, **changes):
        monkeypatch.setattr(stripe.Subscription, "retrieve", offline)
        return sdk(stripe.Subscription, account.put(_sub(subscription_id)))

    monkeypatch.setattr(stripe.Subscription, "modify", modify)
    response = _checkout(db)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["updated"] is True


def test_other_subscriptions_are_ranked_when_one_ends(account):
    """The best one takes over; one we do not sell cannot, or the event would fail."""
    account.put(_sub("sub_unknown", price="price_unknown"))
    account.put(_sub("sub_due", status="past_due"))
    account.put(_sub("sub_best"))
    ended = account.put(_sub("sub_a", status="canceled"))
    db = _db(plan_type="pro_monthly", stripe_subscription_id="sub_a", current_period_end=_iso(20))
    assert _deliver(db, DELETED, ended).status_code == 200
    assert _state(db) == ("pro_monthly", "active", "sub_best")


@pytest.mark.parametrize("ended", [True, False])
def test_the_owner_that_stripe_names_wins(account, ended):
    """The checkout session and the row name one user, the subscription another."""
    other = "22222222-2222-2222-2222-222222222222"
    db = _db(plan_type="pro_monthly", stripe_subscription_id="sub_a", current_period_end=_iso(20))
    db.rows["subscriptions"].append({**_db().rows["subscriptions"][0], "id": other, "user_id": other})
    account.put(_sub("sub_a", status="canceled"))
    account.put(_sub("sub_b", metadata={"user_id": other}))
    asyncio.run(
        SubscriptionService.refresh_stripe_subscription("sub_a" if ended else "sub_b", db, user_id=USER_ID)
    )
    first, second = db.rows["subscriptions"]
    assert first["stripe_subscription_id"] == (None if ended else "sub_a")
    assert second["stripe_subscription_id"] == "sub_b"


# --- trials: Stripe's own, and the ones we grant -----------------------------


@pytest.mark.parametrize(
    ("ended", "state"),
    [
        ("canceled", ("free", "active", None)),
        ("incomplete_expired", ("free", "active", None)),
        ("paused", ("free", "past_due", "sub_a")),
        ("unpaid", ("free", "past_due", "sub_a")),
    ],
)
def test_ending_a_subscription_in_its_own_trial_ends_the_plan(account, ended, state):
    db = _db()
    _deliver(db, UPDATED, account.put(_sub(status="trialing", trial_end=_trial_end(14))))
    assert _state(db) == ("pro_monthly", "trial", "sub_a")
    _deliver(db, UPDATED, account.put(_sub(status=ended, trial_end=_trial_end(14))))
    assert _state(db) == state


def test_bank_is_used_once_a_stripe_trial_was_canceled(account):
    """A ``trial_end`` left on the row would block the claim until it passed."""
    db = _db(referral_credit_months=3)
    _deliver(db, UPDATED, account.put(_sub(status="trialing", trial_end=_trial_end(14))))
    _deliver(db, DELETED, account.put(_sub(status="canceled", trial_end=_trial_end(14))))
    assert db.rows["subscriptions"][0]["trial_end"] is None


@pytest.mark.parametrize("ended", ["canceled", "paused"])
@pytest.mark.parametrize("stripe_trial_end", [None, -30, 14])
def test_a_granted_trial_outlives_the_subscription_on_its_row(account, ended, stripe_trial_end):
    """A referral, or one that extended the Stripe trial, leaves the ID there."""
    db = _db(**TRIAL, stripe_subscription_id="sub_a")
    trial_end = None if stripe_trial_end is None else _trial_end(stripe_trial_end)
    _deliver(db, UPDATED, account.put(_sub(status=ended, trial_end=trial_end)))
    assert _state(db) == ("pro_monthly", "trial", None if ended == "canceled" else "sub_a")


def test_a_grant_outlives_an_unpaid_subscription_the_row_never_held(account):
    """The trial of that subscription says nothing about the grant, however long it is."""
    db = _db(**TRIAL)
    _deliver(db, UPDATED, account.put(_sub("sub_x", status="past_due", trial_end=_trial_end(120))))
    assert _state(db) == ("pro_monthly", "trial", None)


def test_a_stripe_trial_extended_unnoticed_ends_with_the_subscription(account):
    db = _db()
    _deliver(db, UPDATED, account.put(_sub(status="trialing", trial_end=_trial_end(14))))
    _deliver(db, DELETED, account.put(_sub(status="canceled", trial_end=_trial_end(21))))
    assert _state(db) == ("free", "active", None)


def test_a_referral_month_on_a_stripe_trial_outlives_it(account):
    """The grant keeps the period's start, so the start cannot tell them apart."""
    db = _db()
    _deliver(db, UPDATED, account.put(_sub(status="trialing", trial_end=_trial_end(14))))
    asyncio.run(_referral_grant(db))
    _deliver(db, DELETED, account.put(_sub(status="canceled", trial_end=_trial_end(14))))
    assert _state(db) == ("pro_monthly", "trial", None)


def test_the_end_of_a_deleted_users_subscription_is_acknowledged(account):
    db = FakeDB()
    assert _deliver(db, DELETED, account.put(_sub(status="canceled"))).status_code == 200
    assert not db.rows["subscriptions"]


def test_the_fifth_attempt_still_writes(account, monkeypatch):
    db = _db()
    real_read = SubscriptionService._load_row
    reads = []

    async def overtaken_four_times(user_id, db):
        row = dict(await real_read(user_id, db))
        reads.append(row)
        if len(reads) < 5:
            _write(db)
        return row

    monkeypatch.setattr(SubscriptionService, "_load_row", overtaken_four_times)
    assert _deliver(db, UPDATED, account.put(_sub())).status_code == 200
    assert _state(db) == ("pro_monthly", "active", "sub_a")
    assert len(reads) == 5


def test_a_row_that_never_stops_changing_fails_the_event(account, monkeypatch):
    db = _db()
    real_read = SubscriptionService._load_row

    async def always_overtaken(user_id, db):
        row = dict(await real_read(user_id, db))
        _write(db)
        return row

    monkeypatch.setattr(SubscriptionService, "_load_row", always_overtaken)
    assert _deliver(db, UPDATED, account.put(_sub())).status_code == 500
    assert _state(db) == ("free", "active", None)


def test_trialing_subscription_replaces_an_unpaid_one(account):
    account.put(_sub("sub_a", status="past_due"))
    db = _db(plan_type="pro_monthly", status="past_due", stripe_subscription_id="sub_a")
    _deliver(db, UPDATED, account.put(_sub("sub_b", status="trialing")))
    assert _state(db)[1:] == ("trial", "sub_b")


def test_unpaid_subscription_is_recorded_once_the_trial_is_over(account):
    db = _db(**{**TRIAL, "current_period_end": _iso(-1), "trial_end": _iso(-1)})
    _deliver(db, UPDATED, account.put(_sub(status="past_due")))
    assert _state(db) == ("free", "past_due", "sub_a")


def test_deletion_does_not_hit_a_store_purchase_made_meanwhile(account, monkeypatch):
    """The row changes between the read and the UPDATE."""
    db = _db(plan_type="pro_monthly", stripe_subscription_id="sub_a", current_period_end=_iso(20))
    purchase = {**START_ROWS["store"], "stripe_subscription_id": None}
    real_check = SubscriptionService._on_live_trial

    def replaced_after_read(row, now):
        if row["billing_provider"] == "stripe":
            _write(db, **purchase)
        return real_check(row, now)

    monkeypatch.setattr(SubscriptionService, "_on_live_trial", replaced_after_read)
    _deliver(db, DELETED, account.put(_sub(status="canceled")))
    assert _state(db) == ("plus_yearly", "active", None)


def test_row_without_a_period_end_is_repaired(account):
    """Written when only the subscription's own period fields were read."""
    db = _db(
        plan_type="pro_yearly",
        stripe_subscription_id="sub_a",
        current_period_start=_iso(-4.99),
    )
    _deliver(db, UPDATED, account.put(_sub(price="price_pro_yearly", start=-5, end=360)))
    assert _state(db) == ("pro_yearly", "active", "sub_a")


@pytest.mark.parametrize("event_type", [UPDATED, DELETED, FAILED])
def test_event_is_retried_when_stripe_cannot_be_read(account, monkeypatch, event_type):
    db = _db(plan_type="pro_monthly", stripe_subscription_id="sub_a", current_period_end=_iso(20))
    before = dict(db.rows["subscriptions"][0])

    def offline(subscription_id):
        raise stripe.error.APIConnectionError("offline")

    monkeypatch.setattr(stripe.Subscription, "retrieve", offline)
    assert _deliver(db, event_type, _sub()).status_code == 500
    assert db.rows["subscriptions"][0] == before
    assert db.rows["stripe_webhook_events"][0]["status"] == "failed"


@pytest.mark.parametrize("metadata", [{"user_id": USER_ID}, {}], ids=["owner-named", "owner-unknown"])
def test_failed_listing_keeps_the_plan_until_the_retry(account, monkeypatch, metadata):
    account.put(_sub("sub_b", metadata=metadata))
    ended = account.put(_sub("sub_a", status="canceled", metadata=metadata))
    db = _db(
        plan_type="pro_monthly",
        stripe_subscription_id="sub_a",
        current_period_end=_iso(-0.01),
        referral_credit_months=3,
    )
    before = dict(db.rows["subscriptions"][0])

    def offline(**kwargs):
        raise stripe.error.APIConnectionError("offline")

    with monkeypatch.context() as patcher:
        patcher.setattr(stripe.Subscription, "list", offline)
        assert _deliver(db, DELETED, ended).status_code == 500
    asyncio.run(SubscriptionService.get_subscription(USER_ID, db))
    assert db.rows["subscriptions"][0] == before
    assert _deliver(db, DELETED, ended).status_code == 200
    assert _state(db) == ("pro_monthly", "active", "sub_b")
    assert db.rows["subscriptions"][0]["referral_credit_months"] == 3


# --- every order ------------------------------------------------------------

STATUSES = ("active", "trialing", "past_due", "canceled")
RANK = {"active": 2, "trialing": 2, "past_due": 1, "canceled": 0}
ROW_STATUS = {"active": "active", "trialing": "trial", "past_due": "past_due"}
TRIAL_DAYS = {"a": 14, "b": 15}
START_ROWS = {
    "free": {},
    "trial": TRIAL,
    "store": {
        "plan_type": "plus_yearly",
        "billing_provider": "apple",
        "apple_original_transaction_id": "orig",
        "current_period_end": _iso(300),
    },
    "lapsed-store": {
        "plan_type": "plus_yearly",
        "billing_provider": "apple",
        "apple_original_transaction_id": "orig",
        "current_period_end": _iso(-1),
    },
    "refunded-store": {"billing_provider": "apple", "apple_original_transaction_id": "orig"},
    "granted-trial-with-id": {**TRIAL, "stripe_subscription_id": "sub_a"},
    "stripe-trial": {
        "plan_type": "pro_monthly",
        "status": "trial",
        "stripe_subscription_id": "sub_a",
        "current_period_end": _iso(20),
        "trial_end": datetime.fromtimestamp(_trial_end(TRIAL_DAYS["a"]), timezone.utc).isoformat(),
    },
}


def _refresh(db, sub_id):
    return SubscriptionService.refresh_stripe_subscription(sub_id, db)


def _world(name, status):
    """Stripe keeps ``trial_end`` on a subscription after the trial."""
    trial_end = None if status == "active" else _trial_end(TRIAL_DAYS[name])
    return _sub(f"sub_{name}", status=status, trial_end=trial_end)


def _expected(start, statuses):
    """What the user should have, from the state of the world alone."""
    best = max(RANK[status] for status in statuses)
    if start == "store":
        return {("plus_yearly", "active", None)}
    if start in ("trial", "granted-trial-with-id") and best < 2:
        keeps_id = start == "granted-trial-with-id" and statuses[0] != "canceled"
        return {("pro_monthly", "trial", "sub_a" if keeps_id else None)}
    if best == 0:
        return {("free", "active", None)}
    plan = "pro_monthly" if best == 2 else "free"
    return {
        (plan, ROW_STATUS[status], f"sub_{name}")
        for name, status in zip("ab", statuses)
        if RANK[status] == best
    }


WORLDS = list(product(STATUSES, repeat=2))


def test_the_best_subscription_takes_over_from_an_ended_one(account):
    """Every pair, so also in either order of Stripe's list."""
    kinds = list(product(("active", "trialing", "past_due"), ("plus", "pro"), (5, 25)))

    def value(kind):
        status, tier, end = kind
        return RANK[status], tier == "pro", end

    async def run():
        for pair in product(kinds, repeat=2):
            account.subscriptions.clear()
            for name, (status, tier, end) in zip("bc", pair):
                account.put(_sub(f"sub_{name}", f"price_{tier}_monthly", status=status, end=end))
            account.put(_sub("sub_a", status="canceled"))
            db = _db(plan_type="pro_monthly", stripe_subscription_id="sub_a", current_period_end=_iso(20))
            await _refresh(db, "sub_a")
            best = max(map(value, pair))
            expected = {f"sub_{name}" for name, kind in zip("bc", pair) if value(kind) == best}
            assert db.rows["subscriptions"][0]["stripe_subscription_id"] in expected, pair

    asyncio.run(run())


@pytest.mark.parametrize("start", START_ROWS)
def test_every_order_of_events_reaches_the_state_stripe_reports(account, start):
    """Two subscriptions, one or two events each, over each kind of row."""
    orders = {order for extra in ("", "a", "b", "ab") for order in permutations("ab" + extra)}

    async def run():
        for statuses in WORLDS:
            for name, status in zip("ab", statuses):
                account.put(_world(name, status))
            expected = _expected(start, statuses)
            for order in orders:
                db = _db(**START_ROWS[start])
                for name in order:
                    await _refresh(db, f"sub_{name}")
                assert _state(db) in expected, (statuses, order)

    asyncio.run(run())


@pytest.mark.parametrize("start", START_ROWS)
def test_failure_at_any_call_never_leaves_a_worse_plan(account, monkeypatch, start):
    """Stripe or the write fails; Stripe then sends the event again."""
    left = [0]

    def failing(call):
        def wrapped(*args, **kwargs):
            left[0] -= 1
            if left[0] == 0:
                raise stripe.error.APIConnectionError("offline")
            return call(*args, **kwargs)

        return wrapped

    for target, name in (
        (stripe.Subscription, "retrieve"),
        (stripe.Subscription, "list"),
        (FakeBuilder, "update"),
    ):
        monkeypatch.setattr(target, name, failing(getattr(target, name)))

    async def deliver_until_done(db, name, expected):
        for fail_at in range(1, 10):
            before = dict(db.rows["subscriptions"][0])
            left[0] = fail_at
            try:
                return await _refresh(db, f"sub_{name}")
            except stripe.error.APIConnectionError:
                row = db.rows["subscriptions"][0]
                assert {**row, "updated_at": None} == {**before, "updated_at": None} or _state(db) in expected, (name, fail_at)

    async def run():
        for statuses in WORLDS:
            for name, status in zip("ab", statuses):
                account.put(_world(name, status))
            expected = _expected(start, statuses)
            for order in ("ab", "ba"):
                db = _db(**START_ROWS[start])
                for name in order:
                    await deliver_until_done(db, name, expected)
                assert _state(db) in expected, (statuses, order)

    asyncio.run(run())


PAID_B = ("pro_monthly", "active", "sub_b")
HISTORIES = [
    ([("a", "active"), ("b", "past_due"), ("b", "active"), ("a", "canceled")], PAID_B),
    ([("a", "trialing"), ("b", "past_due"), ("b", "active"), ("a", "canceled")], PAID_B),
    ([("a", "trialing"), ("a", "canceled"), ("b", "past_due")], ("free", "past_due", "sub_b")),
    ([("a", "trialing"), ("a", "past_due"), ("a", "canceled")], ("free", "active", None)),
    ([("a", "trialing"), ("a", "past_due")], ("free", "past_due", "sub_a")),
]


@pytest.mark.parametrize(("history", "expected"), HISTORIES)
def test_every_delay_of_events_reaches_the_state_stripe_reports(account, history, expected):
    """The world moves on while events are on their way.

    ``times`` is the step after which each event is delivered, for every
    non-decreasing assignment and every order within one step.
    """
    last = len(history) - 1

    async def run():
        for order in permutations(range(len(history))):
            for times in combinations_with_replacement(range(len(history)), len(history)):
                if any(time_ < event for event, time_ in zip(order, times)) or times[-1] != last:
                    continue
                db, world = _db(), -1
                account.subscriptions.clear()
                for event, time_ in zip(order, times):
                    while world < time_:
                        world += 1
                        account.put(_world(*history[world]))
                    await _refresh(db, f"sub_{history[event][0]}")
                assert _state(db) == expected, (order, times)

    asyncio.run(run())


# --- another writer at every await -------------------------------------------


@contextmanager
def _at_await(monkeypatch, position, intruder):
    """Run ``intruder`` just before the n-th database or Stripe call.

    The code under test holds nothing else that waits, and after one call is
    before the next. Calls run without a thread, which is much faster.
    """
    seen, done = [0], []

    async def to_thread(func, *args, **kwargs):
        if seen[0] == position and not done:
            done.append(True)
            await intruder()
        seen[0] += 1
        return func(*args, **kwargs)

    with monkeypatch.context() as patcher:
        patcher.setattr(asyncio, "to_thread", to_thread)
        yield done


def _write(db, **changes):
    # A new dict: FakeDB hands out the stored one, and a reader keeps its copy.
    written_at = datetime.now(timezone.utc).isoformat()
    db.rows["subscriptions"][0] = {**db.rows["subscriptions"][0], **changes, "updated_at": written_at}


_CLAIM = SubscriptionService._consume_banked_referral_credit


async def _open_the_app(db):
    """The read that spends the bank. Syncs read too, after their write; the
    tests below turn that off to compare the write alone."""
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(SubscriptionService, "_consume_banked_referral_credit", _CLAIM)
        await SubscriptionService.get_subscription(USER_ID, db)


async def _referral_grant(db):
    """apply_referral_credit_atomic, migration 050, for one month."""
    row, now = db.rows["subscriptions"][0], datetime.now(timezone.utc)
    ends = [SubscriptionService._parse_datetime(row[key]) for key in ("current_period_end", "trial_end")]
    if row["plan_type"] != "free" and row["status"] == "active" and ends[0] and ends[0] > now:
        return _write(db, referral_credit_months=row["referral_credit_months"] + 1)
    end = (max(ends[1] or now, now) + timedelta(days=30)).isoformat()
    if row["plan_type"] != "free" and row["status"] == "trial":
        return _write(db, trial_end=end, current_period_end=end)
    _write(
        db,
        plan_type="pro_monthly",
        status="trial",
        current_period_start=now.isoformat(),
        current_period_end=end,
        cancel_at_period_end=False,
        trial_end=end,
    )


async def _promo_grant(db):
    """redeem_promo_atomic, migration 049, for one month."""
    row, now = db.rows["subscriptions"][0], datetime.now(timezone.utc)
    if SubscriptionService._response_from_row(row).plan_type.value != "free":
        return
    trial_end = SubscriptionService._parse_datetime(row["trial_end"])
    end = (max(trial_end or now, now) + timedelta(days=30)).isoformat()
    _write(
        db,
        plan_type="plus_monthly",
        status="trial",
        current_period_start=now.isoformat(),
        current_period_end=end,
        cancel_at_period_end=False,
        trial_end=end,
        stripe_subscription_id=None,
        stripe_customer_id=None,
        apple_original_transaction_id=None,
        google_purchase_token=None,
        billing_provider="stripe",
    )


def _apple(status, start=-10.0, end=20.0):
    return lambda db: SubscriptionService.sync_iap_subscription(
        USER_ID,
        db,
        provider="apple",
        plan_type=PlanType.PRO_YEARLY,
        product_id="pro.yearly",
        status=status,
        current_period_start=_iso(start),
        current_period_end=_iso(end),
        apple_original_transaction_id="orig",
        signed_earlier=True,
    )


OTHER_WRITERS = {
    "app-read": _open_the_app,
    "referral": _referral_grant,
    "promo": _promo_grant,
    "apple-purchase": _apple("active"),
}
CONTESTED_ROWS = {
    "canceled-with-bank": {
        "plan_type": "pro_monthly",
        "stripe_subscription_id": "sub_a",
        "current_period_end": _iso(-0.01),
        "cancel_at_period_end": True,
        "referral_credit_months": 3,
    },
    "stripe-trial": START_ROWS["stripe-trial"],
    "granted-trial-with-id": START_ROWS["granted-trial-with-id"],
    "free": {},
    "apple": {**START_ROWS["lapsed-store"], "billing_product_id": "pro.yearly", "referral_credit_months": 3},
}


def _outcome(db):
    """The row without write times; dates to the hour."""
    row = dict(db.rows["subscriptions"][0])
    row.pop("updated_at", None)
    for key in ("trial_end", "current_period_start", "current_period_end"):
        row[key] = row[key] and str(SubscriptionService._parse_datetime(row[key]).timestamp() // 3600)
    return {key: value for key, value in row.items() if value is not None}


async def _interleavings(monkeypatch, before, event, other):
    """Every way to run ``other`` during ``event`` must equal one of them first."""
    monkeypatch.setattr(SubscriptionService, "_consume_banked_referral_credit", AsyncMock(return_value=None))
    serial = []
    for steps in ((event, other), (other, event)):
        db = before()
        with _at_await(monkeypatch, -1, None):
            for step in steps:
                await step(db)
        serial.append(_outcome(db))
    for position in range(100):
        db = before()
        with _at_await(monkeypatch, position, lambda: other(db)) as done:
            await event(db)
        if not done:
            assert position > 1
            return
        assert _outcome(db) in serial, position
    raise AssertionError("never finished")


@pytest.mark.parametrize("start", CONTESTED_ROWS)
@pytest.mark.parametrize("writer", OTHER_WRITERS)
def test_another_writer_at_any_await_is_not_overwritten(account, monkeypatch, writer, start):
    """A refresh and another change to the row act as if one came first."""

    async def run():
        for statuses in WORLDS:
            for name, status in zip("ab", statuses):
                account.put(_world(name, status))
            await _interleavings(
                monkeypatch,
                lambda: _db(**CONTESTED_ROWS[start]),
                lambda db: _refresh(db, "sub_a"),
                OTHER_WRITERS[writer],
            )

    asyncio.run(run())


@pytest.mark.parametrize("start", CONTESTED_ROWS)
@pytest.mark.parametrize("status", ["active", "past_due", "free"])
def test_another_writer_during_a_store_sync_is_not_overwritten(account, monkeypatch, status, start):
    account.put(_world("a", "active"))
    others = [*OTHER_WRITERS.values(), lambda db: _refresh(db, "sub_a")]

    async def run():
        for other in others:
            await _interleavings(monkeypatch, lambda: _db(**CONTESTED_ROWS[start]), _apple(status, -9), other)

    asyncio.run(run())


@pytest.mark.parametrize("start", CONTESTED_ROWS)
def test_an_older_event_on_another_worker_does_not_win(account, monkeypatch, start):
    """Stripe moves on and the newer event is handled while the older one waits."""

    async def run():
        for old, changed, status, event in product(WORLDS, "ab", STATUSES, "ab"):
            index = "ab".index(changed)
            if old[index] in (status, "canceled"):  # Stripe never brings one back.
                continue
            new = tuple(status if at == index else other for at, other in enumerate(old))

            def world(statuses):
                for name, status in zip("ab", statuses):
                    account.put(_world(name, status))

            async def older_event(db):
                await _refresh(db, f"sub_{event}")

            async def newer(db):
                world(new)
                await _refresh(db, f"sub_{changed}")

            def before():
                world(old)
                return _db(**CONTESTED_ROWS[start])

            await _interleavings(monkeypatch, before, older_event, newer)

    asyncio.run(run())
