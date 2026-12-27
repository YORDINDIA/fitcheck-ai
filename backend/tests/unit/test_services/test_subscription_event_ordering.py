"""Store events in every order: the row ends up on the plan that is paid now.

Apple and Google retry deliveries and do not promise an order. Each scenario
runs the real syncs against the in-memory DB for all permutations. Stripe is
read afresh on every event, see test_stripe_current_state.py.
"""
import asyncio
import importlib.util
from datetime import datetime, timedelta, timezone
from itertools import permutations
from pathlib import Path

import pytest
from hypothesis import given, settings as hypothesis_settings, strategies as st

from app.core.config import settings
from app.models.subscription import PlanType
from app.services.subscription_service import SubscriptionService
from tests.utils.fake_db import FakeDB
from tests.utils.fake_stripe import PRICE_SETTINGS, FakeStripeAccount, subscription

USER_ID = "11111111-1111-1111-1111-111111111111"
NOW = datetime.now(timezone.utc).replace(microsecond=0)


@pytest.fixture(autouse=True)
def _prices(monkeypatch):
    for name, value in PRICE_SETTINGS.items():
        monkeypatch.setattr(settings, name, value)


def _day(offset: float) -> str:
    return (NOW + timedelta(days=offset)).isoformat()


def _seconds(offset: float) -> int:
    return int((NOW + timedelta(days=offset)).timestamp())


def _db(**row) -> FakeDB:
    return FakeDB(
        rows={
            "subscriptions": [
                {
                    "id": "33333333-3333-3333-3333-333333333333",
                    "user_id": USER_ID,
                    "plan_type": "free",
                    "status": "active",
                    "current_period_start": _day(-400),
                    "current_period_end": None,
                    "trial_end": None,
                    "cancel_at_period_end": False,
                    "referral_credit_months": 0,
                    "billing_provider": "stripe",
                    **row,
                }
            ]
        }
    )


def _row(db: FakeDB) -> dict:
    return db.rows["subscriptions"][0]


def _plan(db: FakeDB) -> str:
    return SubscriptionService._response_from_row(_row(db)).plan_type.value


_CURRENT = subscription(sub_id="sub_1", start=_seconds(-10), end=_seconds(20), user_id=USER_ID)


def _stripe(start: float, end: float, sub_id: str = "sub_1", status: str = "active"):
    payload = subscription(
        sub_id=sub_id, start=_seconds(start), end=_seconds(end), status=status, user_id=USER_ID
    )

    async def event(db):
        with pytest.MonkeyPatch.context() as patcher:
            held = [_CURRENT] if _row(db).get("stripe_subscription_id") == "sub_1" else []
            FakeStripeAccount(patcher, *held, payload)
            await SubscriptionService.refresh_stripe_subscription(sub_id, db)

    return event


def _store(provider: str, identifier: str, plan: PlanType, start: float, end: float, status: str = "active", **extra):
    column = "apple_original_transaction_id" if provider == "apple" else "google_purchase_token"
    return lambda db: SubscriptionService.sync_iap_subscription(
        USER_ID,
        db,
        provider=provider,
        plan_type=plan,
        product_id=plan.value,
        status=status,
        current_period_start=_day(start),
        current_period_end=_day(end),
        **{column: identifier},
        **extra,
    )


async def _run(db: FakeDB, events) -> None:
    for event in events:
        await event(db)


PRO_RENEWAL = _stripe(-10, 20)

APPLE_PLUS_YEARLY = _store("apple", "orig", PlanType.PLUS_YEARLY, -100, 265)
APPLE_PRO = _store("apple", "orig", PlanType.PRO_MONTHLY, -40, -10)
APPLE_RENEWAL = _store("apple", "orig", PlanType.PRO_MONTHLY, -10, 20)
APPLE_OLD_REFUND = _store("apple", "orig", PlanType.PRO_MONTHLY, -40, -10, status="free")

# Google reports the original start on every renewal.
GOOGLE_PERIODS = [
    _store("google", "token", PlanType.PRO_MONTHLY, -70, end) for end in (-40, -10, 20)
]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "order", list(permutations((APPLE_PLUS_YEARLY, APPLE_PRO, APPLE_RENEWAL, APPLE_OLD_REFUND)))
)
async def test_apple_upgrade_renewal_and_refund_of_an_earlier_period(order):
    db = _db()
    await _run(db, order)
    assert (_plan(db), _row(db)["current_period_end"]) == ("pro_monthly", _day(20))


@pytest.mark.asyncio
async def test_apple_refund_of_the_current_period_ends_the_plan():
    db = _db()
    await _run(db, [APPLE_RENEWAL, _store("apple", "orig", PlanType.PRO_MONTHLY, -10, 20, "free")])
    assert _plan(db) == "free"
    await APPLE_PRO(db)
    await APPLE_PLUS_YEARLY(db)
    assert _plan(db) == "free"
    await _store("apple", "orig", PlanType.PRO_MONTHLY, -1, 29)(db)
    assert _plan(db) == "pro_monthly"


@pytest.mark.asyncio
@pytest.mark.parametrize("order", list(permutations(GOOGLE_PERIODS)))
async def test_google_renewals_with_a_constant_start(order):
    db = _db()
    await _run(db, order)
    assert (_plan(db), _row(db)["current_period_end"]) == ("pro_monthly", _day(20))


@hypothesis_settings(max_examples=60, deadline=None)
@given(
    rail=st.sampled_from(
        [
            [APPLE_PLUS_YEARLY, APPLE_PRO, APPLE_RENEWAL, APPLE_OLD_REFUND],
            GOOGLE_PERIODS,
        ]
    ),
    data=st.data(),
)
def test_repeated_deliveries_do_not_change_the_outcome(rail, data):
    """Every event delivered at least once, any number of times, in any order."""
    repeats = data.draw(st.lists(st.sampled_from(rail), max_size=4))
    order = data.draw(st.permutations(rail + repeats))
    db = _db()
    asyncio.run(_run(db, order))
    assert (_plan(db), _row(db)["current_period_end"]) == ("pro_monthly", _day(20))


# --- events about a subscription the row does not hold ----------------------

CURRENT_PLANS = {
    "apple": APPLE_RENEWAL,
    "google": GOOGLE_PERIODS[2],
    "stripe": PRO_RENEWAL,
}
OLD_EVENTS = {
    "stripe-canceled": _stripe(-50, 15, "sub_old", "canceled"),
    "stripe-past-due": _stripe(-5, 25, "sub_old", "past_due"),
    "apple-expired": _store("apple", "orig_old", PlanType.PLUS_MONTHLY, -5, -1),
    "google-past-due": _store("google", "token_old", PlanType.PLUS_MONTHLY, -5, 25, "past_due"),
    "apple-refund": _store("apple", "orig_old", PlanType.PLUS_MONTHLY, -5, 25, "free"),
    "google-expired": _store("google", "token_old", PlanType.PLUS_MONTHLY, -5, 25, "free"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("event", OLD_EVENTS)
@pytest.mark.parametrize("current", CURRENT_PLANS)
async def test_events_of_another_subscription_leave_the_current_plan(current, event):
    db = _db()
    await CURRENT_PLANS[current](db)
    before = dict(_row(db))
    await OLD_EVENTS[event](db)
    assert {**_row(db), "updated_at": None} == {**before, "updated_at": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("event", OLD_EVENTS)
async def test_loss_events_do_not_end_a_free_trial(event):
    """A referral or promo trial is not what the old subscription paid for."""
    rail = event.split("-")[0]
    held = {
        "stripe": {"stripe_subscription_id": "sub_old"},
        "apple": {"apple_original_transaction_id": "orig_old"},
        "google": {"google_purchase_token": "token_old"},
    }[rail]
    db = _db(
        plan_type="pro_monthly",
        status="trial",
        billing_provider=rail,
        current_period_start=_day(-1),
        current_period_end=_day(29),
        trial_end=_day(29),
        **held,
    )
    await OLD_EVENTS[event](db)
    assert (_plan(db), _row(db)["status"]) == ("pro_monthly", "trial")


@pytest.mark.asyncio
async def test_unpaid_purchase_does_not_end_a_trial_that_ends_sooner():
    db = _db(plan_type="pro_monthly", status="trial", current_period_end=_day(29), trial_end=_day(29))
    await _store("google", "token", PlanType.PLUS_YEARLY, -5, 360, "past_due")(db)
    assert (_plan(db), _row(db)["status"]) == ("pro_monthly", "trial")


@pytest.mark.asyncio
@pytest.mark.parametrize("purchase", [PRO_RENEWAL, APPLE_RENEWAL, GOOGLE_PERIODS[2]], ids=["stripe", "apple", "google"])
@pytest.mark.parametrize("rail", ["stripe", "apple", "google"])
@pytest.mark.parametrize(
    "held",
    [{}, {"apple_original_transaction_id": "orig", "google_purchase_token": "token"}],
    ids=["new-purchase", "recovered-purchase"],
)
async def test_a_paid_plan_replaces_a_longer_free_trial(rail, purchase, held):
    """The purchase must be recorded even though the trial would end later."""
    db = _db(
        plan_type="plus_monthly",
        status="trial",
        billing_provider=rail,
        current_period_start=_day(-1),
        current_period_end=_day(80),
        trial_end=_day(80),
        **held,
    )
    await purchase(db)
    row = _row(db)
    assert (row["plan_type"], row["status"], row["current_period_end"]) == ("pro_monthly", "active", _day(20))


@pytest.mark.asyncio
@pytest.mark.parametrize("purchase", [APPLE_RENEWAL, GOOGLE_PERIODS[2]], ids=["apple", "google"])
async def test_store_purchase_older_than_the_account_is_restored(purchase):
    """Restore Purchases on an account created after the purchase."""
    db = _db(current_period_start=_day(-1))
    await purchase(db)
    assert _plan(db) == "pro_monthly"


# --- one purchase, after its refund ------------------------------------------

LATE_RENEWAL = _store("apple", "orig", PlanType.PRO_MONTHLY, -10, 20, signed_earlier=True)
REFUND = _store("apple", "orig", PlanType.PRO_MONTHLY, -10, 20, "free")


@pytest.mark.asyncio
async def test_late_apple_renewal_does_not_undo_the_refund_of_that_purchase():
    db = _db()
    await _run(db, [LATE_RENEWAL, REFUND, LATE_RENEWAL])
    assert _plan(db) == "free"
    # The next purchase, a reversed refund and a fresh read still apply.
    for grant in (
        _store("apple", "orig", PlanType.PRO_MONTHLY, -1, 29, signed_earlier=True),
        _store("apple", "orig_2", PlanType.PRO_MONTHLY, -10, 20, signed_earlier=True),
        APPLE_RENEWAL,
    ):
        copy = _db(**_row(db))
        await grant(copy)
        assert _plan(copy) == "pro_monthly"


@pytest.mark.asyncio
async def test_repeated_renewal_of_a_paid_plan_can_still_turn_off_renewing():
    """The same purchase arrives again when the user cancels in the App Store."""
    db = _db()
    await LATE_RENEWAL(db)
    await _store(
        "apple", "orig", PlanType.PRO_MONTHLY, -10, 20, signed_earlier=True, cancel_at_period_end=True
    )(db)
    assert _row(db)["cancel_at_period_end"] is True


@pytest.mark.asyncio
async def test_refund_that_overtakes_its_renewal_blocks_older_snapshots():
    db = _db()
    await _run(db, [APPLE_PRO, REFUND, _store("apple", "orig", PlanType.PLUS_YEARLY, -30, 335)])
    assert _plan(db) == "free"


@pytest.mark.asyncio
async def test_newer_purchase_with_a_shorter_period_applies():
    """Apple can extend a period, so a later purchase may end earlier."""
    db = _db()
    await _run(db, [_store("apple", "orig", PlanType.PRO_MONTHLY, -40, 50), APPLE_RENEWAL])
    assert _row(db)["current_period_end"] == _day(20)


@pytest.mark.asyncio
@pytest.mark.parametrize("current_start", [-20, -1])
async def test_newer_of_two_live_store_purchases_wins(current_start):
    db = _db()
    await _run(db, [_store("google", "token", PlanType.PLUS_MONTHLY, current_start, 40), APPLE_RENEWAL])
    assert _plan(db) == ("pro_monthly" if current_start == -20 else "plus_monthly")


@pytest.mark.asyncio
async def test_refund_does_not_hit_a_purchase_that_replaced_it_meanwhile():
    """The row changes between the read and the UPDATE."""
    db = _db()
    await APPLE_RENEWAL(db)
    real_check = SubscriptionService._on_live_trial

    def replaced_after_read(row, now):
        db.rows["subscriptions"][0] = {
            **_row(db), "apple_original_transaction_id": "orig_new", "updated_at": _day(0)
        }
        return real_check(row, now)

    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(SubscriptionService, "_on_live_trial", replaced_after_read)
        await REFUND(db)
    assert _plan(db) == "pro_monthly"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "row",
    [{"status": "past_due", "current_period_end": _day(10)}, {"current_period_end": _day(-1)}],
    ids=["unpaid", "lapsed"],
)
async def test_paid_purchase_replaces_another_one_that_does_not_pay(row):
    """Even when it began earlier: Google keeps the original start."""
    db = _db(
        plan_type="plus_monthly",
        billing_provider="apple",
        apple_original_transaction_id="orig",
        current_period_start=_day(-31),
        **row,
    )
    await GOOGLE_PERIODS[2](db)
    assert _plan(db) == "pro_monthly"


@pytest.mark.asyncio
async def test_expired_store_purchase_does_not_take_a_row_that_awaits_its_renewal():
    db = _lapsed(1)
    await _store("apple", "orig_old", PlanType.PRO_MONTHLY, -90, -60)(db)
    assert _row(db)["stripe_subscription_id"] == "sub_1"


@pytest.mark.asyncio
async def test_refund_applies_to_a_purchase_made_during_a_trial():
    """The purchase leaves ``trial_end`` on the row."""
    db = _db(plan_type="pro_monthly", status="trial", current_period_end=_day(60), trial_end=_day(60))
    await _run(db, [APPLE_RENEWAL, REFUND])
    assert (_row(db)["plan_type"], _row(db)["current_period_end"]) == ("free", None)


@pytest.mark.asyncio
async def test_refund_after_a_trial_blocks_the_late_renewal():
    """The purchase is older than the trial that was granted on top of it."""
    db = _db(
        plan_type="pro_monthly",
        status="trial",
        billing_provider="apple",
        apple_original_transaction_id="orig",
        current_period_start=_day(-8),
        current_period_end=_day(-1),
        trial_end=_day(-1),
    )
    await _run(db, [REFUND, LATE_RENEWAL])
    assert _plan(db) == "free"


@pytest.mark.asyncio
async def test_late_apple_renewal_of_a_refunded_purchase_leaves_the_bank_trial():
    """The months were spent after the refund; the trial overwrote the period."""
    db = _db(referral_credit_months=3)
    await _run(db, [LATE_RENEWAL, REFUND])
    await SubscriptionService.get_subscription(USER_ID, db)
    trial = dict(_row(db))
    assert (trial["status"], trial["referral_credit_months"]) == ("trial", 0)
    await LATE_RENEWAL(db)
    assert _row(db) == trial
    # The next purchase, a reversed refund and a fresh read still apply.
    for grant in (
        _store("apple", "orig", PlanType.PRO_MONTHLY, 1, 31, signed_earlier=True),
        _store("apple", "orig_2", PlanType.PRO_MONTHLY, -10, 20, signed_earlier=True),
        APPLE_RENEWAL,
    ):
        copy = _db(**_row(db))
        await grant(copy)
        assert (_plan(copy), _row(copy)["status"]) == ("pro_monthly", "active")


@pytest.mark.asyncio
async def test_late_apple_renewal_of_a_lapsed_purchase_replaces_the_bank_trial():
    """Nothing was refunded, so the renewal that failed to arrive was paid."""
    db = _db(referral_credit_months=3)
    await _store("apple", "orig", PlanType.PRO_MONTHLY, -40, -10)(db)
    await SubscriptionService.get_subscription(USER_ID, db)
    assert _row(db)["status"] == "trial"
    await LATE_RENEWAL(db)
    assert (_plan(db), _row(db)["status"]) == ("pro_monthly", "active")


@pytest.mark.asyncio
async def test_a_default_row_does_not_replace_one_created_meanwhile():
    db = _db()
    await APPLE_RENEWAL(db)
    await SubscriptionService.create_default_subscription(USER_ID, db)
    assert _plan(db) == "pro_monthly"


@pytest.mark.asyncio
async def test_repeated_notification_does_not_undo_the_conversion_script(monkeypatch, tmp_path):
    """DID_CHANGE_RENEWAL_STATUS sends the same transaction again."""
    path = Path(__file__).parents[3] / "scripts" / "convert_account_to_free.py"
    spec = importlib.util.spec_from_file_location("convert_account_to_free", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    db = _db()
    db.rows["users"] = [{"id": USER_ID, "email": "a@example.com"}]
    await LATE_RENEWAL(db)
    assert _plan(db) == "pro_monthly"
    monkeypatch.setattr(script, "create_client", lambda url, key: db)
    for name, value in {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SECRET_KEY": "key",
        "EMAIL": "a@example.com",
        "AUDIT_FILE": str(tmp_path / "audit.jsonl"),
    }.items():
        monkeypatch.setenv(name, value)
    assert script.main() == 0
    await LATE_RENEWAL(db)
    assert _plan(db) == "free"

    # Accounts converted before 2026-12 still carry the product id.
    db.rows["subscriptions"][0]["billing_product_id"] = "converted_earlier"
    assert script.main() == 0
    await LATE_RENEWAL(db)
    assert _plan(db) == "free"


# --- banked referral months ---------------------------------------------------


def _lapsed(days_ago: float, **row) -> FakeDB:
    return _db(
        plan_type="plus_monthly",
        current_period_start=_day(-31),
        current_period_end=_day(-days_ago),
        referral_credit_months=3,
        **{"stripe_subscription_id": "sub_1", **row},
    )


HELD = {
    "stripe": ({"stripe_subscription_id": "sub_1"}, _stripe(0, 30)),
    "apple": (
        {"stripe_subscription_id": None, "billing_provider": "apple", "apple_original_transaction_id": "orig"},
        _store("apple", "orig", PlanType.PRO_MONTHLY, 0, 30),
    ),
    "google": (
        {"stripe_subscription_id": None, "billing_provider": "google", "google_purchase_token": "token"},
        _store("google", "token", PlanType.PRO_MONTHLY, -31, 30),
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("rail", HELD)
async def test_opening_the_app_before_the_renewal_arrives_keeps_the_bank(rail):
    held, renewal = HELD[rail]
    db = _lapsed(0.01, **held)
    assert (await SubscriptionService.get_subscription(USER_ID, db)).plan_type == PlanType.FREE
    await renewal(db)
    assert (_plan(db), _row(db)["referral_credit_months"]) == ("pro_monthly", 3)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "db",
    [
        _lapsed(8),
        _lapsed(1, cancel_at_period_end=True),
        _lapsed(1, status="cancelled"),
        _lapsed(1, stripe_subscription_id=None),
        _lapsed(1, status="trial", trial_end=_day(-1)),
        _db(referral_credit_months=3, billing_provider="apple", apple_original_transaction_id="orig"),
    ],
    ids=["grace-over", "canceled", "ended", "nothing-held", "trial-over", "refunded"],
)
async def test_bank_is_used_once_the_plan_is_over(db):
    assert (await SubscriptionService.get_subscription(USER_ID, db)).plan_type == PlanType.PRO_MONTHLY
    assert (_row(db)["status"], _row(db)["referral_credit_months"]) == ("trial", 0)


@pytest.mark.asyncio
async def test_bank_is_used_when_stripe_ends_the_subscription():
    db = _lapsed(1)
    await _stripe(-31, -1, status="canceled")(db)
    assert (await SubscriptionService.get_subscription(USER_ID, db)).plan_type == PlanType.PRO_MONTHLY
