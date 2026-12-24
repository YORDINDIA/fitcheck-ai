"""
Subscription service for managing user subscriptions and usage tracking.
"""
from datetime import datetime, date, timedelta, timezone
from functools import wraps
from typing import Any, Dict, Optional, Union
from dateutil.relativedelta import relativedelta

import asyncio
import stripe
from supabase import Client

from app.core.config import settings
from app.core.exceptions import AIServiceError, DatabaseError, RateLimitError
from app.core.logging_config import get_context_logger
from app.models.subscription import (
    PlanType,
    OperationType,
    SubscriptionStatus,
    SubscriptionResponse,
    UsageLimits,
    SubscriptionWithUsage,
    UsageCheckResult,
)
from app.utils.datetime_util import parse_utc_datetime, utc_today, utcnow, utcnow_iso
from app.utils.db import (
    QUOTA_UNAVAILABLE_CLIENT_MESSAGE,
    execute_with_reconnect,
    is_db_connection_error,
    is_pgrst202_missing_rpc,
    missing_rpc_log_hint,
    unwrap_rpc_bool,
)
from app.utils.stripe_payload import stripe_dict, stripe_subscription_item, stripe_subscription_price_id
from app.utils import maybe_single_data

logger = get_context_logger(__name__)


# The column that names the subscription a row holds, per billing rail.
_IDENTITY_COLUMNS = {
    "stripe": "stripe_subscription_id",
    "apple": "apple_original_transaction_id",
    "google": "google_purchase_token",
}
# How good a Stripe subscription is to hold: paid, not paid, over.
_STRIPE_RANK = {"active": 2, "trialing": 2, "canceled": 0, "incomplete_expired": 0}
# A renewal can reach us this long after the period ended: Pub/Sub keeps Play
# messages for 7 days, Apple and Stripe stop retrying before that.
_RENEWAL_GRACE = timedelta(days=7)
# Each lost attempt means that another writer got through.
_WRITE_ATTEMPTS = 5


class _RowChanged(DatabaseError):
    """Another writer changed the subscription row since it was read."""


def _decide_again_when_the_row_changed(sync):
    """Repeat a sync from its reads when its write came too late.

    The last failure is raised, so that the store or Stripe sends the event
    again.
    """

    @wraps(sync)
    async def repeated(*args, **kwargs):
        for _ in range(_WRITE_ATTEMPTS - 1):
            try:
                return await sync(*args, **kwargs)
            except _RowChanged:
                logger.info("Subscription row changed meanwhile; deciding again")
        return await sync(*args, **kwargs)

    return repeated


def stripe_subscription_rank(subscription: Dict[str, Any]) -> int:
    """2 when paid, 1 when a payment is missing, 0 when it is over for good."""
    return _STRIPE_RANK.get(subscription.get("status", "active"), 1)


async def _retrieve_stripe_subscription(subscription_id: str) -> Dict[str, Any]:
    return stripe_dict(await asyncio.to_thread(stripe.Subscription.retrieve, subscription_id))


def _stripe_timestamp(value: Any) -> Optional[str]:
    """ISO form of a Stripe epoch timestamp."""
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None


def _stripe_period(subscription: Dict[str, Any], key: str) -> Optional[str]:
    # API versions before 2025-03-31 report the period on the subscription,
    # later ones on its items.
    return _stripe_timestamp(
        subscription.get(key) or stripe_subscription_item(subscription).get(key)
    )


class SubscriptionService:
    """Service for managing user subscriptions and usage."""

    @staticmethod
    def _parse_datetime(value: Optional[str]) -> Optional[datetime]:
        # Delegates to the shared helper so every module parses ISO timestamps
        # the same way (Z suffix, naive strings, aware non-UTC -> UTC).
        return parse_utc_datetime(value)

    # ==========================================================================
    # Plan Limit Helpers
    # ==========================================================================

    @staticmethod
    def get_plan_limits(plan_type: PlanType) -> dict:
        """Get the monthly limits for a given plan type."""
        if plan_type in (PlanType.PRO_MONTHLY, PlanType.PRO_YEARLY):
            return {
                "monthly_extractions": settings.PLAN_PRO_MONTHLY_EXTRACTIONS,
                "monthly_generations": settings.PLAN_PRO_MONTHLY_GENERATIONS,
                "monthly_embeddings": settings.PLAN_PRO_MONTHLY_EMBEDDINGS,
            }
        if plan_type in (PlanType.PLUS_MONTHLY, PlanType.PLUS_YEARLY):
            return {
                "monthly_extractions": settings.PLAN_PLUS_MONTHLY_EXTRACTIONS,
                "monthly_generations": settings.PLAN_PLUS_MONTHLY_GENERATIONS,
                "monthly_embeddings": settings.PLAN_PLUS_MONTHLY_EMBEDDINGS,
            }
        return {
            "monthly_extractions": settings.PLAN_FREE_MONTHLY_EXTRACTIONS,
            "monthly_generations": settings.PLAN_FREE_MONTHLY_GENERATIONS,
            "monthly_embeddings": settings.PLAN_FREE_MONTHLY_EMBEDDINGS,
        }

    # All plans that unlock Pro-level features. Plus has lower usage limits
    # than Pro (see get_plan_limits) but the SAME feature entitlement, so it
    # is treated as a paid/entitled plan everywhere features are gated.
    PAID_PLAN_TYPES = (
        PlanType.PLUS_MONTHLY,
        PlanType.PLUS_YEARLY,
        PlanType.PRO_MONTHLY,
        PlanType.PRO_YEARLY,
    )

    # Highest tier — nothing left to upsell. Distinct from PAID_PLAN_TYPES:
    # "has paid features" and "is on the top tier" are different questions now
    # that a middle tier exists, and conflating them either hides an upsell
    # from Plus users or offers Pro users an upgrade to the plan they're on.
    TOP_TIER_PLAN_TYPES = (PlanType.PRO_MONTHLY, PlanType.PRO_YEARLY)

    @staticmethod
    def stripe_price_plan_map() -> dict[str, PlanType]:
        # Unset price IDs must not map: with several None keys the last one
        # (PRO_YEARLY) would win and a missing price ID would silently
        # classify as Pro instead of raising the unknown-price error.
        return {
            price_id: plan_type
            for price_id, plan_type in (
                (settings.STRIPE_PLUS_MONTHLY_PRICE_ID, PlanType.PLUS_MONTHLY),
                (settings.STRIPE_PLUS_YEARLY_PRICE_ID, PlanType.PLUS_YEARLY),
                (settings.STRIPE_PRO_MONTHLY_PRICE_ID, PlanType.PRO_MONTHLY),
                (settings.STRIPE_PRO_YEARLY_PRICE_ID, PlanType.PRO_YEARLY),
            )
            if price_id
        }

    @classmethod
    def effective_plan_type(
        cls,
        plan_type: PlanType,
        status: SubscriptionStatus,
        current_period_end: Optional[datetime],
        trial_end: Optional[datetime],
        now: Optional[datetime] = None,
    ) -> PlanType:
        """Return the plan whose entitlements are currently valid."""
        if not cls.is_paid_plan(plan_type):
            return PlanType.FREE

        check_at = now or utcnow()
        if status == SubscriptionStatus.TRIAL:
            entitled_until = trial_end
        elif status == SubscriptionStatus.ACTIVE:
            entitled_until = current_period_end
        else:
            return PlanType.FREE

        if entitled_until is None:
            return PlanType.FREE
        if entitled_until.tzinfo is None:
            entitled_until = entitled_until.replace(tzinfo=check_at.tzinfo)
        return plan_type if entitled_until > check_at else PlanType.FREE

    @staticmethod
    def is_paid_plan(plan_type: PlanType) -> bool:
        """True for any paid plan (Plus or Pro) — Pro-level features unlocked."""
        return plan_type in SubscriptionService.PAID_PLAN_TYPES

    @staticmethod
    def can_upgrade(plan_type: PlanType) -> bool:
        """True when a higher tier exists to upsell (Free and Plus)."""
        return plan_type not in SubscriptionService.TOP_TIER_PLAN_TYPES

    @staticmethod
    def is_pro_plan(plan_type: PlanType) -> bool:
        """Backward-compatible entitlement check.

        Plus unlocks the same features as Pro (only the usage limits differ),
        so it counts as entitled here. ``SubscriptionResponse.is_pro`` is
        derived from this and means "paid / Pro-feature-entitled".
        """
        return SubscriptionService.is_paid_plan(plan_type)

    @staticmethod
    def plan_display_name(plan_type: PlanType) -> str:
        """Human-readable plan name for messages/UI ("Free" / "Plus" / "Pro")."""
        value = plan_type.value if isinstance(plan_type, PlanType) else str(plan_type)
        if value.startswith("plus"):
            return "Plus"
        if value.startswith("pro"):
            return "Pro"
        return "Free"

    # ==========================================================================
    # Subscription CRUD
    # ==========================================================================

    @staticmethod
    def _response_from_row(data: Dict[str, Any]) -> SubscriptionResponse:
        """Build the API response from a ``subscriptions`` row.

        Shared by the read path (``get_subscription``) and the write paths
        (webhook syncs), which receive the upserted/updated row from
        PostgREST and would otherwise re-fetch it for the same transformation.
        ``effective_plan_type`` applies the entitlement rules (trial/period
        expiry) exactly as the read path does.
        """
        stored_plan_type = PlanType(data.get("plan_type", "free"))
        status = SubscriptionStatus(data.get("status", "active"))
        current_period_end = SubscriptionService._parse_datetime(data.get("current_period_end"))
        trial_end = SubscriptionService._parse_datetime(data.get("trial_end"))
        plan_type = SubscriptionService.effective_plan_type(
            stored_plan_type,
            status,
            current_period_end,
            trial_end,
        )

        return SubscriptionResponse(
            id=data["id"],
            user_id=data["user_id"],
            plan_type=plan_type,
            status=status,
            current_period_start=SubscriptionService._parse_datetime(data.get("current_period_start")) or utcnow(),
            current_period_end=current_period_end,
            cancel_at_period_end=data.get("cancel_at_period_end", False),
            trial_end=trial_end,
            referral_credit_months=data.get("referral_credit_months", 0),
            billing_provider=data.get("billing_provider", "stripe"),
            created_at=SubscriptionService._parse_datetime(data.get("created_at")),
            updated_at=SubscriptionService._parse_datetime(data.get("updated_at")),
            is_pro=SubscriptionService.is_pro_plan(plan_type),
        )

    @staticmethod
    async def _overlay_gift_entitlement(
        user_id: str,
        db: Client,
        response: SubscriptionResponse,
    ) -> SubscriptionResponse:
        """Resolve gifts after a billing read or billing-provider sync."""
        # Keep the import local so the billing service does not own gift
        # issuance and GiftService can still read the base billing row.
        from app.services.gift_service import GiftService

        return await GiftService.overlay_subscription(user_id, response, db)

    @staticmethod
    async def _load_row(user_id: str, db: Client) -> Dict[str, Any]:
        """The user's row; a default free one is created if there is none."""
        for missing in (True, False):
            result = await execute_with_reconnect(
                lambda d: d.table("subscriptions")
                .select("*")
                .eq("user_id", user_id)
                .maybe_single()
                .execute(),
                db,
                extra={"operation": "load_subscription", "user_id": user_id},
                max_retries=2,
            )
            data = maybe_single_data(result)
            if data:
                return data
            if missing:
                logger.info(f"Creating default subscription for user {user_id}")
                await SubscriptionService.create_default_subscription(user_id, db)
        raise DatabaseError("Subscription record could not be loaded after creation")

    @staticmethod
    async def _write_row(row: Dict[str, Any], changes: Dict[str, Any], db: Client) -> Dict[str, Any]:
        """Change ``row`` unless someone wrote it since it was read.

        Every writer sets ``updated_at``, the SQL functions included, so it
        stands for all columns the change was decided from.
        """
        read_at = row.get("updated_at")
        update = (
            db.table("subscriptions")
            .update({**changes, "updated_at": utcnow_iso()})
            .eq("user_id", row["user_id"])
        )
        update = update.eq("updated_at", read_at) if read_at else update.is_("updated_at", "null")
        written = getattr(await asyncio.to_thread(update.execute), "data", None)
        if not written:
            raise _RowChanged("The subscription kept changing while it was updated")
        return written[0]

    @staticmethod
    async def get_subscription(
        user_id: str,
        db: Client,
        *,
        include_gifts: bool = True,
    ) -> SubscriptionResponse:
        """Get user's current subscription."""
        try:
            data = await SubscriptionService._load_row(user_id, db)

            # Banked referral credit is consumed ONCE on the read path
            # (A1-08): when the plan is effectively free and the bank is
            # positive, claim it into a pro trial before building the
            # response. Without this, referral_credit_months accumulated on
            # paying rows were never spent after the paid plan lapsed.
            consumed = await SubscriptionService._consume_banked_referral_credit(
                user_id, db, data
            )
            response = SubscriptionService._response_from_row(consumed or data)
            if not include_gifts:
                return response

            return await SubscriptionService._overlay_gift_entitlement(
                user_id, db, response
            )
        except Exception as e:
            logger.error(f"Error getting subscription for user {user_id}: {e}")
            raise DatabaseError(f"Failed to get subscription: {str(e)}")

    @classmethod
    def _on_live_trial(cls, row: Dict[str, Any], now: datetime) -> bool:
        trial_end = cls._parse_datetime(row.get("trial_end"))
        return row.get("status") == "trial" and trial_end is not None and trial_end > now

    @classmethod
    def _on_granted_trial(cls, row: Dict[str, Any], held: Dict[str, Any], now: datetime) -> bool:
        """Whether a referral, promo or banked-credit trial is running.

        ``held`` is the Stripe subscription on the row, or the incoming one if
        the row has none. An ID stays on the row when a trial is granted, but
        a grant always ends later than the subscription's own trial. A row that
        ends sooner missed an extension by Stripe.
        """
        own_end = None
        if held["id"] == row.get("stripe_subscription_id"):
            own_end = cls._parse_datetime(_stripe_timestamp(held.get("trial_end")))
        return cls._on_live_trial(row, now) and (
            own_end is None or cls._parse_datetime(row["trial_end"]) > own_end
        )

    @classmethod
    def _starts_before_row(cls, row: Dict[str, Any], start: Optional[datetime]) -> bool:
        """Whether the event is about an earlier period than the row records.

        A trial's start is the moment it was granted, so nothing can be
        ordered against it.
        """
        row_start = cls._parse_datetime(row.get("current_period_start"))
        return bool(row.get("status") != "trial" and start and row_start and start < row_start)

    @classmethod
    def _stale_store_snapshot_reason(
        cls,
        row: Optional[Dict[str, Any]],
        provider: str,
        identifier: Optional[str],
        *,
        entitling: bool,
        start: Optional[datetime],
        end: Optional[datetime],
        signed_earlier: bool,
        now: datetime,
    ) -> Optional[str]:
        """Why a store snapshot must not overwrite ``row``, or None to apply it.

        Apple signs a notification when the event happens and may deliver it
        late, so snapshots are ordered by period START: an upgrade can shorten
        the period (Plus yearly to Pro monthly), so an earlier end does not
        mean an older snapshot. The end decides only for one start; Google
        reports the original start on every renewal.
        """
        if not row:
            return None
        row_start = cls._parse_datetime(row.get("current_period_start"))
        row_end = cls._parse_datetime(row.get("current_period_end"))
        on_trial = row.get("status") == "trial"
        same_purchase = row.get(_IDENTITY_COLUMNS[provider]) == identifier
        if (
            signed_earlier
            and same_purchase
            # A refund clears the product but keeps the purchase. A trial
            # granted since then began later than what was refunded.
            and not row.get("billing_product_id")
            and start
            and row_start
            and start <= row_start
        ):
            return "this purchase was refunded or revoked"
        if on_trial or not same_purchase:
            # Not the purchase that pays for the row; a trial has none. Paid
            # beats unpaid; between equals the later one wins.
            row_is_live = (
                row.get("status") in ("active", "trial") and row_end is not None and row_end > now
            )
            if entitling and (on_trial or not row_is_live):
                return None
            if row_is_live and not entitling:
                return "a live plan holds the row"
        if cls._starts_before_row(row, start):
            return "a later period is recorded"
        if start and row_start and start > row_start:
            return None
        if row_end and end and row_end > end:
            return "a later period end is recorded"
        return None

    @classmethod
    def _renewal_may_be_on_its_way(cls, row: Dict[str, Any], now: datetime) -> bool:
        """Whether a paid period ended so recently that its renewal may follow.

        Spending banked months now would lose them: the renewal replaces the
        trial they turned into.
        """
        ended = cls._parse_datetime(row.get("current_period_end"))
        return (
            any(row.get(column) for column in _IDENTITY_COLUMNS.values())
            and row.get("status") not in ("trial", "cancelled")
            and not row.get("cancel_at_period_end")
            and ended is not None
            and ended > now - _RENEWAL_GRACE
        )

    @classmethod
    async def _consume_banked_referral_credit(
        cls,
        user_id: str,
        db: Client,
        row: Dict[str, Any],
        now: Optional[datetime] = None,
    ) -> Optional[Dict[str, Any]]:
        """One-time consumption of banked referral credit (A1-08).

        Banked months (``referral_credit_months``, accumulated by the
        apply_referral_credit_atomic RPC while the user was paying) are spent
        only when the plan is EFFECTIVELY free — no live trial, no active
        paid period. The claim is a single conditional UPDATE whose WHERE
        clause requires ``referral_credit_months > 0`` AND that the row is
        STILL effectively free at write time (no live trial, no active paid
        period). Under Postgres READ COMMITTED the loser of a concurrent claim
        re-checks the updated row and matches nothing, so the bank can never
        be double-spent without a new RPC (no migration needed). The write-time
        effective-free guard is the A1-08 race fix: a concurrent referral grant
        or billing sync that lands between the read and the claim must not be
        clobbered by a stale "effectively free" computed from the earlier
        snapshot.

        Returns the updated row (for building the response) or None when no
        consumption happened.
        """
        check_at = now or utcnow()
        stored_plan_type = PlanType(row.get("plan_type", "free"))
        status = SubscriptionStatus(row.get("status", "active"))
        effective = cls.effective_plan_type(
            stored_plan_type,
            status,
            cls._parse_datetime(row.get("current_period_end")),
            cls._parse_datetime(row.get("trial_end")),
            now=check_at,
        )
        banked = int(row.get("referral_credit_months") or 0)
        if banked <= 0 or effective != PlanType.FREE:
            return None
        if cls._renewal_may_be_on_its_way(row, check_at):
            return None

        trial_end = check_at + relativedelta(months=banked)
        try:
            result = await asyncio.to_thread(
                db.table("subscriptions")
                .update({
                    "plan_type": "pro_monthly",
                    "status": "trial",
                    "current_period_start": check_at.isoformat(),
                    "current_period_end": trial_end.isoformat(),
                    "trial_end": trial_end.isoformat(),
                    "cancel_at_period_end": False,
                    "referral_credit_months": 0,
                    "updated_at": check_at.isoformat(),
                })
                .eq("user_id", user_id)
                .gt("referral_credit_months", 0)
                # The write-time effective-free re-check: a concurrent grant or
                # billing sync that made the row paid/trial after our snapshot
                # must keep its entitlement — the conditional UPDATE then
                # matches zero rows and the newer state survives untouched.
                # Match any row that is EFFECTIVELY free at write time (the
                # same effective_plan_type derivation the read uses): a row
                # whose stored plan_type is still 'pro_monthly' but whose
                # current_period_end and trial_end are both in the past has
                # lapsed to free, so its banked referral months must redeem.
                # Requiring stored plan_type == 'free' here skipped exactly
                # those lapsed-but-still-paid rows and stranded the bank.
                .or_("current_period_end.is.null,current_period_end.lte." + check_at.isoformat())
                .or_("trial_end.is.null,trial_end.lte." + check_at.isoformat())
                .execute
            )
        except Exception as e:
            # Consumption is a read-path optimization, never a blocker: a
            # failed claim leaves the bank in place for the next read.
            logger.warning(
                f"Failed to consume banked referral credit for user {user_id}: {e}"
            )
            return None
        rows = getattr(result, "data", None) or []
        if not rows:
            # Lost the race or the bank was already spent — the row the
            # caller read is still the truth for this response.
            return None
        logger.info(
            "Consumed banked referral credit",
            user_id=user_id,
            months=banked,
        )
        return rows[0]

    @staticmethod
    async def create_default_subscription(user_id: str, db: Client) -> None:
        """Create a default free subscription for a user."""
        try:
            # on_conflict upsert is idempotent, so the reconnect retry is
            # exact-once safe even if the first attempt committed server-side.
            await execute_with_reconnect(
                lambda d: d.table("subscriptions").upsert({
                    "user_id": user_id,
                    "plan_type": "free",
                    "status": "active",
                    "current_period_start": utcnow_iso(),
                }, on_conflict="user_id", ignore_duplicates=True).execute(),
                db,
                extra={"operation": "create_default_subscription", "user_id": user_id},
            )
        except Exception as e:
            logger.error(f"Error creating default subscription for user {user_id}: {e}")
            raise DatabaseError(f"Failed to create subscription: {str(e)}")

    @staticmethod
    async def upgrade_to_pro(
        user_id: str,
        plan_type: PlanType,
        stripe_customer_id: str,
        stripe_subscription_id: str,
        db: Client,
    ) -> SubscriptionResponse:
        """Upgrade user to Pro plan after successful Stripe payment."""
        try:
            now = utcnow()

            # A1-05: never blind-overwrite a newer LIVE store entitlement with
            # a Stripe snapshot — the payload below would null the store's
            # reconciliation identifiers and could downgrade a paid period to
            # a shorter trial. A delayed checkout callback racing a store
            # sync must not clobber the rail that is actually entitled.
            existing_result = await asyncio.to_thread(
                db.table("subscriptions")
                .select("billing_provider,current_period_end")
                .eq("user_id", user_id)
                .maybe_single()
                .execute
            )
            existing = maybe_single_data(existing_result)
            if existing:
                provider = existing.get("billing_provider")
                period_end = SubscriptionService._parse_datetime(
                    existing.get("current_period_end")
                )
                if provider in {"apple", "google"} and period_end and period_end > now:
                    logger.info(
                        "Skipping Stripe upgrade: a newer live store entitlement "
                        "is active",
                        user_id=user_id,
                        existing_provider=provider,
                        existing_period_end=period_end.isoformat(),
                        incoming_stripe_subscription_id=stripe_subscription_id,
                    )
                    return await SubscriptionService.get_subscription(user_id, db)

            # Calculate period end based on plan type (any *_yearly plan = 1 year)
            if plan_type.value.endswith("_yearly"):
                period_end = now + relativedelta(years=1)
            else:
                period_end = now + relativedelta(months=1)

            await asyncio.to_thread(db.table("subscriptions").upsert({
                "user_id": user_id,
                "plan_type": plan_type.value,
                "status": "active",
                "current_period_start": now.isoformat(),
                "current_period_end": period_end.isoformat(),
                # A1-05: a Stripe purchase makes Stripe the billing rail. The
                # old two-store syncs write billing_provider on every snapshot,
                # so a Stripe snapshot that omits it would leave a stale
                # store marker behind and lock the user out of web checkout.
                "billing_provider": "stripe",
                "stripe_customer_id": stripe_customer_id,
                "stripe_subscription_id": stripe_subscription_id,
                "apple_original_transaction_id": None,
                "google_purchase_token": None,
                "google_order_id": None,
                "cancel_at_period_end": False,
                "updated_at": now.isoformat(),
            }, on_conflict="user_id").execute)

            logger.info(f"User {user_id} upgraded to {plan_type.value}")
            return await SubscriptionService.get_subscription(user_id, db)

        except Exception as e:
            logger.error(f"Error upgrading subscription for user {user_id}: {e}")
            raise DatabaseError(f"Failed to upgrade subscription: {str(e)}")

    @classmethod
    async def refresh_stripe_subscription(
        cls,
        subscription_id: str,
        db: Client,
        *,
        user_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Bring the local row in line with what Stripe reports now.

        A webhook payload can be older than the row, so it only names the
        subscription to look at. When that one is over, the row lets go of it
        and takes over another live subscription of the customer, if any.
        ``user_id`` is the owner when neither Stripe nor a row names one.
        Returns the live subscription that the row was offered, if any.
        """
        subscription = await _retrieve_stripe_subscription(subscription_id)
        holder = maybe_single_data(
            await asyncio.to_thread(
                db.table("subscriptions")
                .select("user_id")
                .eq("stripe_subscription_id", subscription_id)
                .maybe_single()
                .execute
            )
        )
        ended = None
        if stripe_subscription_rank(subscription) == 0:
            ended = subscription
            plans = cls.stripe_price_plan_map()
            listed = await asyncio.to_thread(
                stripe.Subscription.list, customer=ended["customer"]
            )
            subscription = max(
                (
                    item
                    for item in stripe_dict(listed)["data"]
                    if stripe_subscription_rank(item) > 0
                    and stripe_subscription_price_id(item) in plans
                ),
                key=lambda item: (
                    stripe_subscription_rank(item),
                    plans[stripe_subscription_price_id(item)] in cls.TOP_TIER_PLAN_TYPES,
                    _stripe_period(item, "current_period_end") or "",
                ),
                default=None,
            )
        elif stripe_subscription_price_id(subscription) not in cls.stripe_price_plan_map():
            # A1-09: raising would make Stripe retry the event forever.
            # Nothing is granted; the row keeps its state until the price
            # ID is configured.
            logger.warning(
                "Ignoring Stripe subscription with unknown price",
                stripe_subscription_id=subscription_id,
            )
            return None

        def owner(item: Dict[str, Any]) -> Optional[str]:
            return (
                (item.get("metadata") or {}).get("user_id")
                or user_id
                or (holder or {}).get("user_id")
            )

        if subscription and owner(subscription):
            await cls.sync_stripe_subscription(owner(subscription), subscription["id"], db)
        if ended:
            # Last, so that the row goes from one paid subscription to the
            # next in one write, and stays as it is while Stripe is down.
            await cls._release_stripe_subscription(ended, owner(ended), db)
        return subscription

    @classmethod
    @_decide_again_when_the_row_changed
    async def _release_stripe_subscription(
        cls, ended: Dict[str, Any], user_id: Optional[str], db: Client
    ) -> None:
        """Take an ended subscription off the row that still holds it, if any."""

        async def find(column: str, value: str) -> Optional[Dict[str, Any]]:
            query = db.table("subscriptions").select("*").eq(column, value).maybe_single()
            return maybe_single_data(await asyncio.to_thread(query.execute))

        row = await find("stripe_subscription_id", ended["id"])
        if not row:
            # An event from before the end may be about to give it to the
            # owner's row on another worker. The mark makes that one read again.
            row = await find("user_id", user_id) if user_id else None
            if row:
                await cls._write_row(row, {}, db)
            return
        changes: Dict[str, Any] = {"stripe_subscription_id": None}
        if not cls._on_granted_trial(row, ended, utcnow()):
            changes.update(
                {
                    "plan_type": "free",
                    "status": "active",
                    "current_period_end": None,
                    "trial_end": None,
                    "cancel_at_period_end": False,
                }
            )
        await cls._write_row(row, changes, db)
        logger.info("Stripe subscription ended", stripe_subscription_id=ended["id"])

    @classmethod
    @_decide_again_when_the_row_changed
    async def sync_stripe_subscription(
        cls,
        user_id: str,
        subscription_id: str,
        db: Client,
    ) -> SubscriptionResponse:
        """Write what Stripe reports about a subscription to the user's row.

        Stripe is the source of truth for the price, status, period dates, and
        cancellation flag. It is read after the row: if a newer event is
        handled meanwhile, the row changes and this older state is not written.
        """
        existing = await cls._load_row(user_id, db)
        stripe_subscription = await _retrieve_stripe_subscription(subscription_id)
        status = {
            "active": SubscriptionStatus.ACTIVE,
            "trialing": SubscriptionStatus.TRIAL,
        }.get(stripe_subscription.get("status", "active"), SubscriptionStatus.PAST_DUE)
        now = utcnow()
        rank = stripe_subscription_rank(stripe_subscription)
        # Stripe is authoritative: accept a plan only from the configured
        # price map. A changed/stale price must fail closed (raise below)
        # instead of granting a metadata-based entitlement.
        plan_type = cls.stripe_price_plan_map().get(stripe_subscription_price_id(stripe_subscription))
        if plan_type is None:
            raise DatabaseError(
                f"Stripe subscription {stripe_subscription.get('id', 'unknown')} has an unknown price; billing sync requires a configured price ID"
            )
        held_id = existing.get("stripe_subscription_id")
        # A plan change keeps the ID, so another ID is another subscription.
        another_held = held_id and held_id != subscription_id
        held = (
            await _retrieve_stripe_subscription(held_id) if another_held else stripe_subscription
        )
        period_end = cls._parse_datetime(existing.get("current_period_end"))
        skip_reason = None
        if rank == 0:
            skip_reason = "it has ended"
        elif rank < 2 and cls._on_granted_trial(existing, held, now):
            skip_reason = "a trial is running"
        elif another_held and stripe_subscription_rank(held) >= rank:
            # The row stays with the one it holds unless this one is better.
            skip_reason = "another subscription holds the row"
        elif (
            existing.get("billing_provider") in ("apple", "google")
            and existing.get("status") != "trial"
            and period_end
            and period_end > now
        ):
            skip_reason = "a live store plan holds the row"
        if skip_reason:
            logger.info(
                f"Skipping Stripe subscription: {skip_reason}",
                user_id=user_id,
                incoming_subscription_id=subscription_id,
            )
            # The mark, see _release_stripe_subscription.
            await cls._write_row(existing, {}, db)
            return await cls.get_subscription(user_id, db)

        payload = {
            "plan_type": plan_type.value,
            "status": status.value,
            # A1-05: the Stripe rail is authoritative whenever a Stripe
            # snapshot applies — carry the rail marker and clear store
            # identities so a lapsed store marker can never lock the user out
            # of web checkout or let a stale store refund downgrade the row.
            "billing_provider": "stripe",
            "stripe_customer_id": stripe_subscription.get("customer"),
            "stripe_subscription_id": subscription_id,
            "apple_original_transaction_id": None,
            "google_purchase_token": None,
            "google_order_id": None,
            "current_period_start": _stripe_period(stripe_subscription, "current_period_start")
            or now.isoformat(),
            "current_period_end": _stripe_period(stripe_subscription, "current_period_end"),
            "trial_end": _stripe_timestamp(stripe_subscription.get("trial_end")),
            "cancel_at_period_end": bool(stripe_subscription.get("cancel_at_period_end", False)),
        }
        written = await cls._write_row(existing, payload, db)
        logger.info(
            "Synchronized Stripe subscription",
            user_id=user_id,
            stripe_subscription_id=subscription_id,
            plan_type=plan_type.value,
            status=status.value,
        )
        return await cls._overlay_gift_entitlement(user_id, db, cls._response_from_row(written))

    @classmethod
    @_decide_again_when_the_row_changed
    async def sync_iap_subscription(
        cls,
        user_id: str,
        db: Client,
        *,
        provider: str,
        plan_type: PlanType,
        status: str,
        current_period_start: Optional[str] = None,
        current_period_end: Optional[str] = None,
        cancel_at_period_end: Optional[bool] = False,
        product_id: Optional[str] = None,
        apple_original_transaction_id: Optional[str] = None,
        google_purchase_token: Optional[str] = None,
        google_order_id: Optional[str] = None,
        signed_earlier: bool = False,
        now: Optional[datetime] = None,
    ) -> SubscriptionResponse:
        """Synchronize the local subscription from a store-verified purchase.

        ``provider`` must be "apple" or "google"; the row's billing_provider
        becomes that store, and the other stores' identity columns are cleared
        so a stale Stripe/other-store snapshot can never be applied on top.

        ``status`` accepts the normalized store states: "active" (entitled),
        "past_due" (payment problem, keep plan but flag), or "free" (expired /
        refunded / revoked — downgrade to the free plan). Anything else fails
        closed rather than inventing an entitlement.

        ``signed_earlier`` marks a snapshot that was signed when an event
        happened and may arrive late, unlike one read from the store just now.
        ``_stale_store_snapshot_reason`` decides whether it is outdated.
        """
        if provider not in ("apple", "google"):
            raise DatabaseError(f"Unknown billing provider: {provider}")
        if not SubscriptionService.is_paid_plan(plan_type):
            raise DatabaseError(f"Store billing cannot map to plan {plan_type.value}")

        check_at = now or utcnow()

        identity_column = _IDENTITY_COLUMNS[provider]
        claimed_identifier = (
            apple_original_transaction_id if provider == "apple" else google_purchase_token
        )
        incoming_start = cls._parse_datetime(current_period_start)
        existing = await cls._load_row(user_id, db)

        # Store-verified "free" means the store refunded/expired the purchase.
        # Downgrade to the free plan but KEEP the owning store's transaction
        # identity: later notifications (renewal after resubscribe, refund
        # follow-ups) resolve the user via apple_original_transaction_id /
        # google_purchase_token, and wiping it would orphan the row from the
        # webhook ledger. Only a NEW store purchase (below)
        # clears and replaces identity.
        if status == "free":
            # The webhook resolves the user through the account token too, so
            # the refunded purchase may be one the row no longer holds, or an
            # earlier renewal of the one it does. Neither ends the plan that is
            # paid for now. Without an identifier there is nothing to compare.
            if (
                (claimed_identifier and existing.get(identity_column) != claimed_identifier)
                or cls._starts_before_row(existing, incoming_start)
                or cls._on_live_trial(existing, check_at)
            ):
                logger.info(
                    "Ignoring store refund/revocation: it does not concern the current plan",
                    user_id=user_id,
                    provider=provider,
                    incoming_identifier=claimed_identifier,
                )
                return await cls.get_subscription(user_id, db)

            downgrade_payload = {
                "plan_type": "free",
                "status": "active",
                "billing_provider": provider,
                "current_period_end": None,
                "cancel_at_period_end": False,
                "billing_product_id": None,
            }
            if current_period_start:
                # Marks which purchase ended, so a late snapshot of an earlier
                # period cannot restore the plan.
                downgrade_payload["current_period_start"] = current_period_start
            if provider == "apple":
                # A replaced rail's identity (if any) is stale; keep only the
                # owning store's.
                downgrade_payload["google_purchase_token"] = None
                downgrade_payload["google_order_id"] = None
            elif provider == "google":
                # A replaced rail's identity (if any) is stale; keep only the
                # owning store's.
                downgrade_payload["apple_original_transaction_id"] = None
            written = await cls._write_row(existing, downgrade_payload, db)
            logger.info(
                "Store purchase expired/refunded; downgraded to free",
                user_id=user_id,
                provider=provider,
                plan_type=plan_type.value,
            )
            return await cls._overlay_gift_entitlement(user_id, db, cls._response_from_row(written))

        status_map = {
            "active": SubscriptionStatus.ACTIVE,
            "past_due": SubscriptionStatus.PAST_DUE,
        }
        if status not in status_map:
            raise DatabaseError(
                f"Unknown store entitlement status '{status}'; refusing to grant"
            )
        stored_status = status_map[status]

        incoming_end = cls._parse_datetime(current_period_end)
        stale_reason = cls._stale_store_snapshot_reason(
            existing,
            provider,
            claimed_identifier,
            entitling=stored_status == SubscriptionStatus.ACTIVE
            and incoming_end is not None
            and incoming_end > check_at,
            start=incoming_start,
            end=incoming_end,
            signed_earlier=signed_earlier,
            now=check_at,
        )
        if stale_reason:
            logger.info(
                f"Skipping store snapshot: {stale_reason}",
                user_id=user_id,
                provider=provider,
                incoming_identifier=claimed_identifier,
            )
            return await cls.get_subscription(user_id, db)

        payload = {
            "plan_type": plan_type.value,
            "status": stored_status.value,
            "billing_provider": provider,
            "current_period_start": current_period_start or check_at.isoformat(),
            "current_period_end": current_period_end,
            "billing_product_id": product_id,
            # Only the owning store's identity is kept; the others are
            # cleared so a stale snapshot from a replaced rail cannot match.
            "apple_original_transaction_id": (
                apple_original_transaction_id if provider == "apple" else None
            ),
            "google_purchase_token": (
                google_purchase_token if provider == "google" else None
            ),
            "google_order_id": google_order_id if provider == "google" else None,
            "stripe_customer_id": None,
            "stripe_subscription_id": None,
        }

        # None means "this payload does not say" — leave the stored flag alone.
        # Only the App Store Server Notification carries autoRenewStatus, so a
        # Restore Purchases (which re-registers the same transaction with no
        # renewal info) would otherwise clear a cancellation the user really
        # made. Omitting the column preserves it.
        if cancel_at_period_end is not None:
            payload["cancel_at_period_end"] = cancel_at_period_end

        # One store transaction belongs to exactly one account at a time. A
        # downgraded row keeps its store identity on purpose (see the "free"
        # branch above), so the same store account resubscribing under a
        # different FitCheck account would leave TWO rows carrying one
        # identifier — and the webhook's identifier lookup (iap.py
        # `_user_id_for_store_purchase`) would then have to guess. Strip the
        # identifier from every OTHER user's row as this one claims it: the
        # retention intent is preserved for the owning row, and the lookup stays
        # single-valued.
        if claimed_identifier:
            try:
                # Release is not just identity cleanup: the previous owner's
                # row must LOSE the entitlement too, or one verified
                # transaction would keep two accounts on the paid plan
                # (A1-01). Best-effort downgrade to free alongside the
                # identifier strip; the caller's entitlement write below is
                # what the user is waiting on, so a failure here only logs.
                #
                # Entitlement matches effective_plan_type: a refunded or
                # period-lapsed paid plan_type is NOT entitled and must still
                # be released, or it blocks a valid resubscription. An
                # actively entitled paid row is left alone so the migration-
                # 052 unique index can 23505 the second claimant.
                others = await asyncio.to_thread(
                    db.table("subscriptions")
                    .select("user_id,plan_type,status,current_period_end,trial_end,updated_at")
                    .eq(identity_column, claimed_identifier)
                    .neq("user_id", user_id)
                    .execute
                )
                stale_rows: list = []
                for row in getattr(others, "data", None) or []:
                    try:
                        other_plan = PlanType(row.get("plan_type") or PlanType.FREE.value)
                    except ValueError:
                        other_plan = PlanType.FREE
                    try:
                        other_status = SubscriptionStatus(
                            row.get("status") or SubscriptionStatus.ACTIVE.value
                        )
                    except ValueError:
                        other_status = SubscriptionStatus.ACTIVE
                    if cls.effective_plan_type(
                        other_plan,
                        other_status,
                        cls._parse_datetime(row.get("current_period_end")),
                        cls._parse_datetime(row.get("trial_end")),
                        check_at,
                    ) != PlanType.FREE:
                        continue
                    released = {
                        identity_column: None,
                        "plan_type": "free",
                        "status": "active",
                        "current_period_end": None,
                        "cancel_at_period_end": False,
                        "billing_product_id": None,
                    }
                    stale_rows.append(await cls._write_row(row, released, db))
                if stale_rows:
                    logger.warning(
                        "Released store identifier from a previous owner and "
                        "downgraded their plan to free",
                        user_id=user_id,
                        provider=provider,
                        previous_user_ids=[r.get("user_id") for r in stale_rows],
                    )
            except Exception as error:  # noqa: BLE001
                # Non-fatal: the entitlement write below is what the user is
                # waiting on. A leftover duplicate is logged and the webhook
                # resolver still picks the most recently updated row.
                logger.warning(
                    "Could not release store identifier from other rows",
                    user_id=user_id,
                    provider=provider,
                    error=str(error)[:200],
                )

        written = await cls._write_row(existing, payload, db)
        logger.info(
            "Synchronized store subscription",
            user_id=user_id,
            provider=provider,
            plan_type=plan_type.value,
            status=stored_status.value,
            product_id=product_id,
        )
        return await cls._overlay_gift_entitlement(user_id, db, cls._response_from_row(written))

    @staticmethod
    async def cancel_subscription(user_id: str, db: Client) -> SubscriptionResponse:
        """Cancel subscription at period end."""
        try:
            # Store-billed subscriptions are managed in the App Store / Play
            # Store settings, never by the Stripe cancellation path. Refuse so
            # a stale client button cannot silently claim a store cancellation.
            sub_result = await asyncio.to_thread(
                db.table("subscriptions")
                .select("billing_provider")
                .eq("user_id", user_id)
                .maybe_single()
                .execute
            )
            sub_data = maybe_single_data(sub_result)
            provider = (sub_data or {}).get("billing_provider", "stripe")
            if provider in ("apple", "google"):
                raise DatabaseError(
                    "This subscription is billed through the "
                    f"{'App Store' if provider == 'apple' else 'Play Store'}; "
                    "manage it there instead."
                )

            await asyncio.to_thread(db.table("subscriptions").update({
                "cancel_at_period_end": True,
                "updated_at": utcnow_iso(),
            }).eq("user_id", user_id).execute)

            logger.info(f"Subscription cancelled for user {user_id}")
            return await SubscriptionService.get_subscription(user_id, db)

        except Exception as e:
            logger.error(f"Error cancelling subscription for user {user_id}: {e}")
            raise DatabaseError(f"Failed to cancel subscription: {str(e)}")

    # ==========================================================================
    # Usage Tracking
    # ==========================================================================

    @staticmethod
    def _get_current_period_start() -> date:
        """Get the start of the current billing period (first of the month)."""
        today = utc_today()
        return date(today.year, today.month, 1)

    @staticmethod
    def _get_current_period_end() -> date:
        """Get the end of the current billing period (last day of the month)."""
        today = utc_today()
        next_month = today + relativedelta(months=1)
        return date(next_month.year, next_month.month, 1) - timedelta(days=1)

    @staticmethod
    async def get_or_create_usage_record(user_id: str, db: Client) -> dict:
        """Get or create the usage record for the current billing period."""
        period_start = SubscriptionService._get_current_period_start()

        def _new_record() -> dict:
            return {
                "user_id": user_id,
                "period_start": period_start.isoformat(),
                "monthly_extractions": 0,
                "monthly_generations": 0,
                "monthly_embeddings": 0,
            }

        async def _insert_record() -> dict:
            # Insert-only upsert on the (user_id, period_start) unique key
            # (migration 007) so the reconnect retry is exact-once safe even
            # if the first attempt committed server-side before the response
            # was lost. `ignore_duplicates` (DO NOTHING) is deliberate: a
            # merge-upsert would re-apply this zeroed payload as an UPDATE,
            # wiping any increments a concurrent caller made between our
            # select-miss and this upsert (TOCTOU on month rollover). We then
            # re-read the authoritative row instead of returning the local
            # zeroed dict.
            await execute_with_reconnect(
                lambda d: d.table("subscription_usage").upsert(
                    _new_record(),
                    on_conflict="user_id,period_start",
                    ignore_duplicates=True,
                ).execute(),
                db,
                extra={"operation": "create_usage_record", "user_id": user_id},
            )
            result = await execute_with_reconnect(
                lambda d: d.table("subscription_usage")
                .select("*")
                .eq("user_id", user_id)
                .eq("period_start", period_start.isoformat())
                .maybe_single()
                .execute(),
                db,
                extra={"operation": "get_or_create_usage_record_reload", "user_id": user_id},
            )
            if not result or not result.data:
                raise DatabaseError("Failed to create usage record")
            return result.data

        try:
            result = await execute_with_reconnect(
                lambda d: d.table("subscription_usage")
                .select("*")
                .eq("user_id", user_id)
                .eq("period_start", period_start.isoformat())
                .maybe_single()
                .execute(),
                db,
                extra={"operation": "get_or_create_usage_record", "user_id": user_id},
            )

            if result and result.data:
                return result.data

            # Create new usage record for this period
            return await _insert_record()

        except Exception as e:
            if "PGRST116" in str(e):  # No rows returned
                # Create new usage record
                return await _insert_record()
            raise

    @staticmethod
    async def get_usage(
        user_id: str,
        db: Client,
        subscription: Optional[SubscriptionResponse] = None,
    ) -> UsageLimits:
        """Get user's current monthly usage and limits.

        ``subscription`` may be passed in by callers that already fetched it
        (``get_subscription_with_usage``), avoiding a second row fetch per
        request on the endpoint the mobile app polls.
        """
        try:
            # Subscription and usage record are independent reads; run them
            # concurrently (unless the caller already has the subscription).
            # return_exceptions keeps a failing leg from leaving the other
            # task dangling; the subscription error is re-raised below.
            if subscription is None:
                results = await asyncio.gather(
                    SubscriptionService.get_subscription(user_id, db),
                    SubscriptionService.get_or_create_usage_record(user_id, db),
                    return_exceptions=True,
                )
                if isinstance(results[0], BaseException):
                    raise results[0]
                subscription, usage_record = results
            else:
                usage_record = await SubscriptionService.get_or_create_usage_record(user_id, db)

            limits = SubscriptionService.get_plan_limits(subscription.plan_type)

            used_extractions = usage_record.get("monthly_extractions", 0)
            used_generations = usage_record.get("monthly_generations", 0)
            used_embeddings = usage_record.get("monthly_embeddings", 0)

            return UsageLimits(
                monthly_extractions_limit=limits["monthly_extractions"],
                monthly_generations_limit=limits["monthly_generations"],
                monthly_embeddings_limit=limits["monthly_embeddings"],
                monthly_extractions=used_extractions,
                monthly_generations=used_generations,
                monthly_embeddings=used_embeddings,
                monthly_extractions_remaining=max(0, limits["monthly_extractions"] - used_extractions),
                monthly_generations_remaining=max(0, limits["monthly_generations"] - used_generations),
                monthly_embeddings_remaining=max(0, limits["monthly_embeddings"] - used_embeddings),
                period_start=SubscriptionService._get_current_period_start(),
                period_end=SubscriptionService._get_current_period_end(),
            )

        except Exception as e:
            logger.error(f"Error getting usage for user {user_id}: {e}")
            raise DatabaseError(f"Failed to get usage: {str(e)}")

    @staticmethod
    def _coerce_operation_type(operation_type: Union[OperationType, str]) -> OperationType:
        """Normalize an operation type to OperationType.

        Strings and OperationType members are both accepted at the boundary so
        existing callers (which pass bare literals like "extraction") keep
        working. Unknown values raise ValueError instead of silently branching
        into a fallback.
        """
        try:
            return OperationType(operation_type)
        except ValueError as exc:
            raise ValueError(f"Unknown operation type: {operation_type}") from exc

    @staticmethod
    async def check_limit(
        user_id: str,
        operation_type: Union[OperationType, str],
        db: Client,
        count: int = 1,
        _retry: bool = True,
    ) -> UsageCheckResult:
        """Check if user can perform an operation based on their plan limits."""
        try:
            op = SubscriptionService._coerce_operation_type(operation_type)
            subscription = await SubscriptionService.get_subscription(user_id, db)
            limits = SubscriptionService.get_plan_limits(subscription.plan_type)
            usage_record = await SubscriptionService.get_or_create_usage_record(user_id, db)

            # Map operation type to usage field
            field_map = {
                OperationType.EXTRACTION: ("monthly_extractions", "monthly_extractions"),
                OperationType.GENERATION: ("monthly_generations", "monthly_generations"),
                OperationType.EMBEDDING: ("monthly_embeddings", "monthly_embeddings"),
            }

            usage_field, limit_field = field_map[op]
            current_count = usage_record.get(usage_field, 0)
            limit = limits.get(limit_field, 0)
            remaining = max(0, limit - current_count)

            allowed = (current_count + count) <= limit

            message = None
            if not allowed:
                plan_name = SubscriptionService.plan_display_name(subscription.plan_type)
                message = (
                    f"You've reached your monthly {op.value} limit ({limit}) "
                    f"on the {plan_name} plan."
                )
                # Only upsell when a higher tier actually exists - a Pro user
                # at their cap must not be told to "upgrade to Pro".
                if SubscriptionService.can_upgrade(subscription.plan_type):
                    message += " Upgrade to Pro for more!"
                else:
                    # Counters reset on the calendar month
                    # (_get_current_period_start), not on the billing date.
                    message += " Your limit resets at the start of the next month."

            return UsageCheckResult(
                allowed=allowed,
                current_count=current_count,
                limit=limit,
                remaining=remaining,
                plan_type=subscription.plan_type,
                message=message,
            )

        except Exception as e:
            # Retry once on a dead pooled HTTP/2 connection (gateway restart /
            # idle). is_db_connection_error covers httpx transport errors AND
            # the embedded h2 `<ConnectionTerminated ...>` repr, whichever the
            # installed postgrest/httpx version surfaces.
            if _retry and is_db_connection_error(e):
                logger.warning(f"Connection error for user {user_id}, retrying: {e}")
                from app.db.connection import SupabaseDB
                new_db = SupabaseDB.rebuild_service_client(db)
                return await SubscriptionService.check_limit(
                    user_id, operation_type, new_db, count, _retry=False
                )
            logger.error(f"Error checking limit for user {user_id}: {e}")
            raise DatabaseError(f"Failed to check limit: {str(e)}")

    @staticmethod
    async def increment_usage(
        user_id: str,
        operation_type: Union[OperationType, str],
        db: Client,
        count: int = 1,
    ) -> None:
        """Atomically reserve usage for an operation.

        The previous check-then-increment sequence allowed concurrent
        requests to pass the same preflight check and overshoot a plan limit.
        The hosted Supabase RPC performs the conditional increment while the
        usage row is locked.
        """
        try:
            op = SubscriptionService._coerce_operation_type(operation_type)
            period_start = SubscriptionService._get_current_period_start()

            # Map operation type to column
            column_map = {
                OperationType.EXTRACTION: "monthly_extractions",
                OperationType.GENERATION: "monthly_generations",
                OperationType.EMBEDDING: "monthly_embeddings",
            }

            column = column_map[op]

            # A1-07: deliberately NOT wrapped in execute_with_reconnect — the
            # RPC is a non-idempotent conditional counter increment. If the
            # first call committed server-side but the response was lost on a
            # dead pooled connection, an automatic retry would reserve the
            # same admission twice (double monthly quota + inflated totals)
            # or return false against the now-inflated counter while the
            # first reservation stays consumed. Fail closed instead: the
            # connection error below becomes the friendly retryable 503, and
            # callers already retry admission at a higher layer. (Mirrors the
            # daily twin AISettingsService.reserve_usage.)
            await SubscriptionService.get_or_create_usage_record(user_id, db)

            subscription = await SubscriptionService.get_subscription(user_id, db)
            limits = SubscriptionService.get_plan_limits(subscription.plan_type)

            result = await asyncio.to_thread(db.rpc("reserve_usage", {
                "p_user_id": user_id,
                "p_period_start": period_start.isoformat(),
                "p_field": column,
                "p_count": count,
                "p_limit": limits[column],
            }).execute)

            # `reserve_usage` returns a scalar BOOLEAN, so PostgREST keys the
            # result by the function name rather than a column name.
            reserved = unwrap_rpc_bool(result, "reserve_usage")
            if reserved is not True:
                raise RateLimitError(
                    f"You've reached your monthly {op.value} limit ({limits[column]})."
                )

            logger.debug(f"Incremented {op.value} usage for user {user_id} by {count}")

        except RateLimitError:
            raise
        except Exception as e:
            if is_pgrst202_missing_rpc(e):
                # Fail closed if the reservation migration is unavailable. A
                # best-effort counter is not safe for entitlement enforcement.
                # PostgREST answers a missing RPC with PGRST202 ("Could not
                # find the function ... in the schema cache") - the migrations
                # that create reserve_usage (022/024/026) were not applied to
                # the hosted DB. Log the actionable hint for operators; the
                # client-facing message stays friendly (observed 2026-07-31:
                # every quota admission failed this way).
                logger.error(
                    missing_rpc_log_hint("reserve_usage"),
                    user_id=user_id,
                    function="reserve_usage",
                    migrations="022/024/026",
                    rpc_error=str(e),
                )
            else:
                logger.error(f"Error incrementing usage for user {user_id}: {e}")
            raise AIServiceError(
                QUOTA_UNAVAILABLE_CLIENT_MESSAGE,
                retryable=True,
            ) from e

    # ==========================================================================
    # Combined Methods
    # ==========================================================================

    @staticmethod
    async def get_subscription_with_usage(user_id: str, db: Client) -> SubscriptionWithUsage:
        """Get subscription and usage in one call."""
        subscription = await SubscriptionService.get_subscription(user_id, db)
        usage = await SubscriptionService.get_usage(user_id, db, subscription=subscription)

        return SubscriptionWithUsage(
            subscription=subscription,
            usage=usage,
        )


# =============================================================================
# Subscription route queries (app/api/v1/subscription.py)
# =============================================================================
#
# Every PostgREST query the subscription route ran directly. The route keeps
# the Stripe calls, the settings reads, webhook signature checks, idempotency
# decisions, error mapping, and response shaping. Each function returns the
# raw Supabase response the route reads. Each query keeps the wrapper it had
# in the route (asyncio.to_thread or a direct chain), so thread behavior is
# unchanged.


# -----------------------------------------------------------------------------
# Checkout and portal
# -----------------------------------------------------------------------------


async def fetch_checkout_subscription_row(db: Any, user: Any) -> Any:
    """Read the billing columns that checkout branches on (0 or 1 rows)."""
    return await asyncio.to_thread(
        db.table("subscriptions")
        .select("stripe_customer_id,stripe_subscription_id,plan_type,status,billing_provider")
        .eq("user_id", user["id"])
        .maybe_single()
        .execute
    )


async def set_checkout_customer_id(db: Any, user: Any, customer_id: str) -> Any:
    """Store a newly created Stripe customer ID on the user's subscription row."""
    return await asyncio.to_thread(db.table("subscriptions").update({
        "stripe_customer_id": customer_id,
        "updated_at": utcnow_iso(),
    }).eq("user_id", user["id"]).execute)


async def fetch_portal_customer_row(db: Any, user: Any) -> Any:
    """Read the Stripe customer ID for the portal session (0 or 1 rows)."""
    return await asyncio.to_thread(
        db.table("subscriptions")
        .select("stripe_customer_id")
        .eq("user_id", user["id"])
        .maybe_single()
        .execute
    )


async def fetch_stripe_subscription_row(db: Any, user: Any) -> Any:
    """Read the Stripe subscription ID for cancellation (0 or 1 rows)."""
    return await asyncio.to_thread(
        db.table("subscriptions")
        .select("stripe_subscription_id")
        .eq("user_id", user["id"])
        .maybe_single()
        .execute
    )


# -----------------------------------------------------------------------------
# Stripe webhook: event ledger (stripe_webhook_events)
# -----------------------------------------------------------------------------


async def insert_webhook_event(db: Any, event_id: Any, event: Any, status: str) -> Any:
    """Record one Stripe event as received."""
    return await asyncio.to_thread(
        db.table("stripe_webhook_events")
        .insert({"event_id": event_id, "event_type": event["type"], "status": status})
        .execute
    )


async def fetch_webhook_event_row(db: Any, event_id: Any) -> Any:
    """Read the ledger row of one Stripe event (0 or 1 rows)."""
    return await asyncio.to_thread(
        db.table("stripe_webhook_events")
        .select("event_id,event_type,status,processing_started_at,attempts")
        .eq("event_id", event_id)
        .maybe_single()
        .execute
    )


async def claim_webhook_event(
    db: Any,
    event_id: Any,
    status: str,
    claim_started: Any,
    previous_attempts: int,
    previous_started: Any,
) -> Any:
    """Claim one Stripe event with a compare-and-swap on the observed lease.

    The route passes the lease it observed. A None lease matches a row whose
    processing_started_at is null.
    """
    query = (
        db.table("stripe_webhook_events")
        .update({
            "status": status,
            "processing_started_at": claim_started,
            "attempts": previous_attempts + 1,
        })
        .eq("event_id", event_id)
    )
    if previous_started is not None:
        query = query.eq("processing_started_at", previous_started)
    else:
        query = query.is_("processing_started_at", "null")
    return await asyncio.to_thread(query.execute)


async def mark_webhook_event_failed(
    db: Any,
    event_id: Any,
    status: str,
    error: Exception,
    claim_started: Any,
) -> Any:
    """Record a failed processing attempt on the claimed Stripe event."""
    return await asyncio.to_thread(
        db.table("stripe_webhook_events")
        .update({"status": status, "last_error": str(error)[:1000]})
        .eq("event_id", event_id)
        .eq("processing_started_at", claim_started)
        .execute
    )


async def mark_webhook_event_processed(db: Any, event_id: Any, status: str, claim_started: Any) -> Any:
    """Record a successful processing attempt on the claimed Stripe event."""
    return await asyncio.to_thread(
        db.table("stripe_webhook_events")
        .update({"status": status, "processed_at": utcnow_iso(), "last_error": None})
        .eq("event_id", event_id)
        .eq("processing_started_at", claim_started)
        .execute
    )
