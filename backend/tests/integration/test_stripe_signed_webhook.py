"""Every handled Stripe event type, as a genuinely signed payload.

The request goes through ``stripe.Webhook.construct_event`` and the real
services against the in-memory DB. The older webhook tests patch
``construct_event`` to return a dict, which is not what the SDK returns.
"""
import json
import time
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
import stripe
from fastapi.testclient import TestClient
from hypothesis import given, settings as hypothesis_settings, strategies as st

import app.main as main_module
from app.api.v1.deps import get_db
from app.core.config import settings
from app.utils.stripe_payload import stripe_dict
from tests.utils.fake_db import FakeDB
from tests.utils.fake_stripe import (
    PRICE_SETTINGS,
    WEBHOOK_SECRET,
    FakeStripeAccount,
    event_body,
    sdk,
    signature,
    subscription,
)

USER_ID = "11111111-1111-1111-1111-111111111111"
VOUCHER_ID = "22222222-2222-2222-2222-222222222222"
DAY = 86_400
NOW = int(time.time())


@pytest.fixture(autouse=True)
def _stripe_configuration(monkeypatch):
    for name, value in {**PRICE_SETTINGS, "STRIPE_GIFT_PRO_3M_PRICE_ID": "price_gift_3"}.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(stripe, "api_key", None)


@pytest.fixture
def account(monkeypatch):
    return FakeStripeAccount(monkeypatch)


def _iso(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()


def _sub_row(**overrides):
    return {
        "id": "33333333-3333-3333-3333-333333333333",
        "user_id": USER_ID,
        "plan_type": "free",
        "status": "active",
        "current_period_start": _iso(NOW - 10 * DAY),
        "current_period_end": None,
        "cancel_at_period_end": False,
        "trial_end": None,
        "referral_credit_months": 0,
        "billing_provider": "stripe",
        **overrides,
    }


def _paid_row(**overrides):
    return _sub_row(
        **{
            "plan_type": "pro_monthly",
            "stripe_subscription_id": "sub_1",
            "current_period_end": _iso(NOW + 20 * DAY),
            **overrides,
        }
    )


def _voucher(**overrides):
    return {
        "id": VOUCHER_ID,
        "public_id": "44444444-4444-4444-8444-444444444444",
        "token_version": 1,
        "artwork_version": 1,
        "purchaser_user_id": USER_ID,
        "source": "paid",
        "duration_months": 3,
        "retail_value_cents": 6_000,
        "currency": "USD",
        "from_name": "Sam",
        "to_name": "Riley",
        "message": None,
        "status": "issued",
        "payment_status": "paid",
        "amount_paid_cents": 6_000,
        "amount_refunded_cents": 0,
        "stripe_checkout_session_id": "cs_gift",
        "stripe_payment_intent_id": "pi_gift",
        "created_at": _iso(NOW),
        "expires_at": _iso(NOW + 300 * DAY),
        **overrides,
    }


def _deliver(db, event_type, obj, event_id="evt_1"):
    body = event_body(event_type, obj, event_id)
    app = main_module.app
    app.dependency_overrides[get_db] = lambda: db
    try:
        return TestClient(app, raise_server_exceptions=False).post(
            "/api/v1/subscription/webhook",
            content=body,
            headers={"stripe-signature": signature(body)},
        )
    finally:
        app.dependency_overrides.clear()


def _assert_processed(db, response, event_type):
    assert response.status_code == 200, response.text
    assert response.json() == {"received": True}
    (ledger,) = db.rows["stripe_webhook_events"]
    assert (ledger["event_id"], ledger["event_type"], ledger["status"]) == ("evt_1", event_type, "processed")
    # Everything written must survive PostgREST's JSON encoding.
    json.dumps([db.inserts, db.updates])


@pytest.mark.parametrize("period_on_items", [True, False])
def test_checkout_completed_activates_the_subscription(period_on_items):
    db = FakeDB(rows={"subscriptions": [_sub_row()]})
    retrieved = sdk(
        stripe.Subscription,
        subscription(start=NOW, end=NOW + 30 * DAY, period_on_items=period_on_items),
    )
    session = {
        "id": "cs_1",
        "object": "checkout.session",
        "customer": "cus_1",
        "subscription": "sub_1",
        "metadata": {"user_id": USER_ID, "plan_type": "pro_monthly"},
    }

    with patch("stripe.Subscription.retrieve", return_value=retrieved):
        response = _deliver(db, "checkout.session.completed", session)

    _assert_processed(db, response, "checkout.session.completed")
    row = db.rows["subscriptions"][0]
    assert row["plan_type"] == "pro_monthly"
    assert row["stripe_subscription_id"] == "sub_1"
    assert row["current_period_start"] == _iso(NOW)
    assert row["current_period_end"] == _iso(NOW + 30 * DAY)


def test_checkout_completed_without_metadata_is_acknowledged():
    """A payment link session has ``metadata: null``."""
    db = FakeDB()
    response = _deliver(
        db, "checkout.session.completed", {"id": "cs_1", "object": "checkout.session", "metadata": None}
    )
    _assert_processed(db, response, "checkout.session.completed")


def test_checkout_completed_without_a_subscription_grants_nothing():
    """/checkout cannot create such a session; if one arrives, it must be seen."""
    row = _sub_row()
    db = FakeDB(rows={"subscriptions": [dict(row)]})
    session = {
        "id": "cs_1",
        "object": "checkout.session",
        "customer": "cus_1",
        "subscription": None,
        "metadata": {"user_id": USER_ID, "plan_type": "pro_monthly"},
    }
    assert _deliver(db, "checkout.session.completed", session).status_code == 500
    assert db.rows["subscriptions"] == [row]
    assert db.rows["stripe_webhook_events"][0]["status"] == "failed"


def test_checkout_completed_fulfils_a_gift():
    db = FakeDB(
        rows={
            "gift_vouchers": [
                _voucher(status="pending", payment_status="pending", stripe_payment_intent_id=None)
            ]
        }
    )
    metadata = {
        "purchase_kind": "gift_voucher",
        "voucher_id": VOUCHER_ID,
        "purchaser_user_id": USER_ID,
        "duration_months": "3",
    }
    session = {
        "id": "cs_gift",
        "object": "checkout.session",
        "mode": "payment",
        "payment_status": "paid",
        "payment_intent": "pi_gift",
        "amount_total": 6_000,
        "currency": "usd",
        "customer": "cus_1",
        "client_reference_id": VOUCHER_ID,
        "metadata": metadata,
    }
    expanded = {
        **session,
        "line_items": {
            "object": "list",
            "data": [{"id": "li_1", "object": "item", "quantity": 1, "price": {"id": "price_gift_3", "object": "price"}}],
        },
    }

    with patch("stripe.checkout.Session.retrieve", return_value=sdk(stripe.checkout.Session, expanded)):
        response = _deliver(db, "checkout.session.completed", session)

    _assert_processed(db, response, "checkout.session.completed")
    voucher = db.rows["gift_vouchers"][0]
    assert (voucher["status"], voucher["payment_status"]) == ("issued", "paid")
    assert voucher["stripe_payment_intent_id"] == "pi_gift"


@pytest.mark.parametrize("period_on_items", [True, False])
def test_subscription_updated_applies_the_new_period(account, period_on_items):
    db = FakeDB(rows={"subscriptions": [_paid_row()]})
    payload = subscription(
        start=NOW,
        end=NOW + 30 * DAY,
        user_id=USER_ID,
        period_on_items=period_on_items,
        cancel_at_period_end=True,
    )

    response = _deliver(db, "customer.subscription.updated", account.put(payload))

    _assert_processed(db, response, "customer.subscription.updated")
    row = db.rows["subscriptions"][0]
    assert row["current_period_end"] == _iso(NOW + 30 * DAY)
    assert row["cancel_at_period_end"] is True


@pytest.mark.parametrize("user_id", [USER_ID, None])
def test_subscription_deleted_ends_the_plan(account, user_id):
    db = FakeDB(rows={"subscriptions": [_paid_row()]})
    payload = subscription(
        start=NOW - 10 * DAY, end=NOW + 20 * DAY, status="canceled", user_id=user_id, ended_at=NOW
    )

    response = _deliver(db, "customer.subscription.deleted", account.put(payload))

    _assert_processed(db, response, "customer.subscription.deleted")
    row = db.rows["subscriptions"][0]
    assert (row["plan_type"], row["stripe_subscription_id"]) == ("free", None)


@pytest.mark.parametrize("event_type", ["customer.subscription.updated", "customer.subscription.deleted"])
def test_subscription_event_with_null_metadata_uses_the_stored_id(account, event_type):
    db = FakeDB(rows={"subscriptions": [_paid_row()]})
    payload = subscription(start=NOW, end=NOW + 30 * DAY, metadata=None)

    _assert_processed(db, _deliver(db, event_type, account.put(payload)), event_type)
    assert db.rows["subscriptions"][0]["current_period_end"] == _iso(NOW + 30 * DAY)


@pytest.mark.parametrize(
    "link",
    [
        {"subscription": "sub_1"},
        {
            "parent": {
                "type": "subscription_details",
                "subscription_details": {"subscription": "sub_1", "metadata": {}},
            }
        },
    ],
    ids=["before-2025-03-31", "current"],
)
def test_invoice_payment_failed_marks_the_plan_past_due(account, link):
    db = FakeDB(rows={"subscriptions": [_paid_row()]})
    account.put(subscription(start=NOW, end=NOW + 30 * DAY, status="past_due", user_id=USER_ID))

    response = _deliver(
        db, "invoice.payment_failed", {"id": "in_1", "object": "invoice", "created": NOW, **link}
    )

    _assert_processed(db, response, "invoice.payment_failed")
    assert db.rows["subscriptions"][0]["status"] == "past_due"


def test_charge_refunded_voids_the_gift():
    db = FakeDB(rows={"gift_vouchers": [_voucher()], "gift_entitlement_grants": []})
    charge = {
        "id": "ch_1",
        "object": "charge",
        "payment_intent": "pi_gift",
        "amount": 6_000,
        "amount_refunded": 6_000,
        "refunded": True,
        "metadata": {"purchase_kind": "gift_voucher"},
    }

    response = _deliver(db, "charge.refunded", charge)

    _assert_processed(db, response, "charge.refunded")
    voucher = db.rows["gift_vouchers"][0]
    assert (voucher["status"], voucher["payment_status"]) == ("voided", "refunded")
    assert voucher["amount_refunded_cents"] == 6_000


@pytest.mark.parametrize(
    ("event_type", "dispute_status", "before", "after"),
    [
        ("charge.dispute.created", "needs_response", "paid", "review"),
        ("charge.dispute.closed", "won", "review", "paid"),
        ("charge.dispute.closed", "lost", "review", "disputed"),
    ],
)
def test_disputes_move_the_gift_payment_state(event_type, dispute_status, before, after):
    db = FakeDB(
        rows={"gift_vouchers": [_voucher(payment_status=before)], "gift_entitlement_grants": []}
    )
    dispute = {
        "id": "dp_1",
        "object": "dispute",
        "charge": "ch_1",
        "payment_intent": "pi_gift",
        "status": dispute_status,
        "metadata": {},
    }
    charge = sdk(
        stripe.Charge,
        {"id": "ch_1", "object": "charge", "payment_intent": "pi_gift", "metadata": {"purchase_kind": "gift_voucher"}},
    )

    with patch("stripe.Charge.retrieve", return_value=charge), patch(
        "stripe.Dispute.retrieve", return_value=sdk(stripe.Dispute, dispute)
    ):
        response = _deliver(db, event_type, dispute)

    _assert_processed(db, response, event_type)
    assert db.rows["gift_vouchers"][0]["payment_status"] == after


def test_tampered_payload_is_rejected():
    db = FakeDB()
    body = event_body("customer.subscription.deleted", {"id": "sub_1", "object": "subscription"})
    main_module.app.dependency_overrides[get_db] = lambda: db
    try:
        response = TestClient(main_module.app).post(
            "/api/v1/subscription/webhook",
            content=body.replace("sub_1", "sub_2"),
            headers={"stripe-signature": signature(body)},
        )
    finally:
        main_module.app.dependency_overrides.clear()
    assert response.status_code == 400
    assert db.inserts == []


def test_stripe_dict_converts_maps_and_decimals():
    """``currency_options`` is a map of objects, which ``to_dict()`` skips."""
    wire = {
        "id": "price_1",
        "object": "price",
        "unit_amount_decimal": "0.000000000001",
        "currency_options": {"eur": {"unit_amount": 100, "unit_amount_decimal": "100"}},
    }
    assert stripe_dict(sdk(stripe.Price, wire)) == wire


_KEYS = st.sampled_from(["id", "items", "data", "metadata", "price", "get", "object_id", "parent"])
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers(-(2**53), 2**53) | st.text(max_size=5),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(_KEYS, inner, max_size=3),
    max_leaves=8,
)


@given(obj=st.dictionaries(_KEYS, _JSON, max_size=4))
@hypothesis_settings(max_examples=100, deadline=None)
def test_stripe_dict_restores_the_wire_payload(obj):
    body = event_body("customer.subscription.updated", obj)
    event = stripe.Webhook.construct_event(body, signature(body), WEBHOOK_SECRET)

    plain = stripe_dict(event)

    assert plain == json.loads(body)
    assert json.loads(json.dumps(plain)) == plain
    assert stripe_dict(plain) == plain
