"""Gift refund and dispute events in every order.

Stripe does not promise an order, so the voucher must end in the state Stripe
reports, whichever event arrives last.
"""
from itertools import permutations
from unittest.mock import patch

import pytest
import stripe

from app.core.exceptions import ServiceError
from app.services.gift_service import GiftService
from tests.utils.fake_db import FakeDB
from tests.utils.fake_stripe import sdk

VOUCHER_ID = "22222222-2222-2222-2222-222222222222"
METADATA = {"purchase_kind": "gift_voucher"}


def _refund(amount: int):
    return (
        "charge.refunded",
        {
            "payment_intent": "pi_1",
            "metadata": METADATA,
            "amount": 6_000,
            "amount_refunded": amount,
            "refunded": amount == 6_000,
        },
    )


def _dispute(event: str, status: str):
    return (
        f"charge.dispute.{event}",
        {"id": "dp_1", "payment_intent": "pi_1", "charge": "ch_1", "metadata": METADATA, "status": status},
    )


OPENED = _dispute("created", "needs_response")
WON = _dispute("closed", "won")
LOST = _dispute("closed", "lost")


def _db(status: str = "claimed") -> FakeDB:
    return FakeDB(
        rows={
            "gift_vouchers": [
                {
                    "id": VOUCHER_ID,
                    "status": status,
                    "payment_status": "paid",
                    "amount_paid_cents": 6_000,
                    "amount_refunded_cents": 0,
                    "stripe_payment_intent_id": "pi_1",
                }
            ],
            "gift_entitlement_grants": [{"voucher_id": VOUCHER_ID, "status": "active"}],
        }
    )


async def _deliver(db: FakeDB, events, dispute_status: str) -> None:
    current = sdk(stripe.Dispute, {"id": "dp_1", "object": "dispute", "status": dispute_status})
    with patch("stripe.Dispute.retrieve", return_value=current):
        for event_type, payload in events:
            await GiftService.process_payment_event(event_type, payload, db)


def _state(db: FakeDB):
    voucher = db.rows["gift_vouchers"][0]
    grant = db.rows["gift_entitlement_grants"][0]
    return (voucher["status"], voucher["payment_status"], voucher["amount_refunded_cents"], grant["status"])


SCENARIOS = [
    pytest.param([OPENED, WON], ("claimed", "paid", 0, "active"), id="dispute-won"),
    pytest.param(
        [_refund(1_000), OPENED, WON],
        ("claimed", "partially_refunded", 1_000, "active"),
        id="partial-refund-and-dispute-won",
    ),
    pytest.param([OPENED, LOST], ("revoked", "disputed", 0, "revoked"), id="dispute-lost"),
    pytest.param(
        [_refund(1_000), _refund(2_500)],
        ("claimed", "partially_refunded", 2_500, "active"),
        id="two-partial-refunds",
    ),
    pytest.param(
        [_refund(1_000), _refund(2_500), _refund(6_000)],
        ("revoked", "refunded", 6_000, "revoked"),
        id="refunded-in-steps",
    ),
    pytest.param(
        [OPENED, WON, _refund(6_000)], ("revoked", "refunded", 6_000, "revoked"), id="won-then-refunded"
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("events", "expected"), SCENARIOS)
async def test_every_order_with_a_repeat_ends_in_the_same_state(events, expected):
    dispute_status = "lost" if LOST in events else "won"
    for order in permutations(events):
        for repeated in order:
            db = _db()
            await _deliver(db, [*order, repeated], dispute_status)
            assert _state(db) == expected, (order, repeated)


@pytest.mark.asyncio
async def test_partial_refund_does_not_end_an_open_dispute():
    db = _db()
    await _deliver(db, [OPENED, _refund(1_000)], "needs_response")
    assert _state(db) == ("claimed", "review", 1_000, "active")


@pytest.mark.asyncio
async def test_unreadable_dispute_is_retried():
    db = _db()
    with patch("stripe.Dispute.retrieve", side_effect=stripe.error.APIConnectionError("offline")):
        with pytest.raises(ServiceError):
            await GiftService.process_payment_event(*OPENED, db)
    assert _state(db) == ("claimed", "paid", 0, "active")
