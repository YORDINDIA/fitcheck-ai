"""Genuine Stripe wire shapes for tests.

Everything here goes through the real SDK: webhook payloads are signed and
verified by ``stripe.Webhook.construct_event``, and API results are
``StripeObject`` instances. Since stripe-python 15 those are not dicts and
have no ``.get()``, which dict-shaped doubles hide.
"""
import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional

import stripe

WEBHOOK_SECRET = "whsec_test"

PRICE_SETTINGS = {
    "STRIPE_SECRET_KEY": "sk_test",
    "STRIPE_WEBHOOK_SECRET": WEBHOOK_SECRET,
    "STRIPE_PLUS_MONTHLY_PRICE_ID": "price_plus_monthly",
    "STRIPE_PLUS_YEARLY_PRICE_ID": "price_plus_yearly",
    "STRIPE_PRO_MONTHLY_PRICE_ID": "price_pro_monthly",
    "STRIPE_PRO_YEARLY_PRICE_ID": "price_pro_yearly",
}


def signature(body: str, secret: str = WEBHOOK_SECRET) -> str:
    timestamp = int(time.time())
    digest = hmac.new(secret.encode(), f"{timestamp}.{body}".encode(), hashlib.sha256)
    return f"t={timestamp},v1={digest.hexdigest()}"


def event_body(event_type: str, obj: Dict[str, Any], event_id: str = "evt_1") -> str:
    return json.dumps(
        {
            "id": event_id,
            "object": "event",
            "type": event_type,
            "created": int(time.time()),
            "data": {"object": obj},
        }
    )


def sdk(cls: Any, payload: Dict[str, Any]) -> Any:
    """What a ``stripe.X.retrieve/create/list`` call returns for ``payload``."""
    return cls.construct_from(payload, "sk_test")


def subscription(
    *,
    sub_id: str = "sub_1",
    price: str = "price_pro_monthly",
    start: int,
    end: int,
    status: str = "active",
    user_id: Optional[str] = None,
    period_on_items: bool = True,
    **extra: Any,
) -> Dict[str, Any]:
    """A subscription; the period moved onto the items in API 2025-03-31."""
    period = {"current_period_start": start, "current_period_end": end}
    item = {"id": "si_1", "object": "subscription_item", "price": {"id": price, "object": "price"}}
    payload = {
        "id": sub_id,
        "object": "subscription",
        "customer": "cus_1",
        "status": status,
        "metadata": {"user_id": user_id} if user_id else {},
        "cancel_at_period_end": False,
        "trial_end": None,
        "items": {"object": "list", "data": [item]},
    }
    (item if period_on_items else payload).update(period)
    return {**payload, **extra}


class FakeStripeAccount:
    """The subscriptions Stripe knows, as they are now.

    Patches the SDK's read calls, so a webhook payload can be older than what
    a retrieve returns.
    """

    def __init__(self, monkeypatch: Any, *subscriptions: Dict[str, Any]):
        self.subscriptions = {item["id"]: item for item in subscriptions}
        monkeypatch.setattr(stripe.Subscription, "retrieve", self._retrieve)
        monkeypatch.setattr(stripe.Subscription, "list", self._list)

    def put(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.subscriptions[payload["id"]] = payload
        return payload

    def _retrieve(self, subscription_id: str) -> Any:
        return sdk(stripe.Subscription, self.subscriptions[subscription_id])

    def _list(self, *, customer: str) -> Any:
        """Stripe leaves canceled subscriptions out of the default list."""
        return sdk_list(
            *(
                item
                for item in self.subscriptions.values()
                if item["customer"] == customer and item["status"] != "canceled"
            )
        )


def sdk_list(*items: Dict[str, Any]) -> Any:
    """What a ``stripe.X.list`` call returns."""
    return sdk(stripe.ListObject, {"object": "list", "data": list(items)})


def paid_invoice(intent_id: str) -> Dict[str, Any]:
    """An invoice with expanded ``payments``; it has no ``payment_intent`` field."""
    payment = {"type": "payment_intent", "payment_intent": intent_id}
    return {
        "id": "in_1",
        "object": "invoice",
        "payments": {
            "object": "list",
            "data": [{"id": "inpay_1", "object": "invoice_payment", "status": "paid", "payment": payment}],
        },
    }


def payment_intent(intent_id: str, amount: int, status: str = "succeeded") -> Any:
    return sdk(
        stripe.PaymentIntent,
        {"id": intent_id, "object": "payment_intent", "status": status, "amount": amount, "currency": "usd"},
    )


def refund(refund_id: str, amount: int, charge: str, status: str = "succeeded") -> Dict[str, Any]:
    return {
        "id": refund_id,
        "object": "refund",
        "status": status,
        "amount": amount,
        "currency": "usd",
        "charge": charge,
    }
