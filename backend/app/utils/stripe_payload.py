"""Plain-dict view of Stripe SDK objects, and readers for fields that move."""
from decimal import Decimal
from typing import Any, Dict, Optional

import stripe


def stripe_dict(value: Any) -> Any:
    """Turn an SDK result into nested plain dicts, at the edge where it arrives.

    Since stripe-python 15 a ``StripeObject`` is not a dict and has no
    ``.get()``. The SDK's own ``to_dict()`` leaves StripeObjects inside maps
    and nested lists, so recurse here. Amounts the SDK parsed to Decimal go
    back to the string Stripe sent, which keeps the result JSON-serialisable.
    """
    if isinstance(value, stripe.StripeObject):
        value = value.to_dict(recursive=False)
    if isinstance(value, dict):
        return {key: stripe_dict(item) for key, item in value.items()}
    if isinstance(value, list):
        return [stripe_dict(item) for item in value]
    return format(value, "f") if isinstance(value, Decimal) else value


def stripe_id(reference: Any) -> Any:
    """ID of an expandable field, which holds the ID or the whole object."""
    return reference.get("id") if isinstance(reference, dict) else reference


def stripe_subscription_item(subscription: Any) -> Dict[str, Any]:
    """First item of a Stripe subscription, ``{}`` when it carries none.

    The app sells single-item subscriptions. A bare subscription ID (an
    unexpanded reference) has no items either.
    """
    items = subscription.get("items") if isinstance(subscription, dict) else None
    data = (items or {}).get("data")
    return data[0] if data else {}


def stripe_subscription_price_id(subscription: Any) -> Optional[str]:
    """Price ID of a Stripe subscription, whether or not the price is expanded."""
    return stripe_id(stripe_subscription_item(subscription).get("price"))


def stripe_invoice_subscription_id(invoice: Dict[str, Any]) -> Optional[str]:
    """Subscription an invoice bills; moved under ``parent`` in API 2025-03-31."""
    details = (invoice.get("parent") or {}).get("subscription_details") or {}
    return stripe_id(invoice.get("subscription") or details.get("subscription"))
