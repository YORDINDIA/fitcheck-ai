"""Import pages and paid plans under any order of events."""

import asyncio
from datetime import datetime, timedelta, timezone

from hypothesis import given, strategies as st

from app.models.subscription import PlanType, SubscriptionStatus
from app.services.social_import_job_store import SocialImportJobStore
from app.services.subscription_service import SubscriptionService
from tests.utils.fake_db import FakeDB

pages = st.lists(st.lists(st.sampled_from([*"abcdefgh", None]), max_size=5), max_size=4)


@given(pages=pages)
def test_overlapping_pages_import_each_photo_once_and_in_order(pages):
    db = FakeDB({"social_import_jobs": [{"id": "job", "user_id": "user"}]})

    async def discover():
        saved = 0
        for page in pages:
            photos = [{"source_photo_id": photo, "source_photo_url": f"https://cdn/{photo}"} for photo in page]
            saved += len(
                await SocialImportJobStore.add_discovered_photos(
                    db, job_id="job", user_id="user", start_ordinal=saved, photos=photos
                )
            )

    asyncio.run(discover())

    rows = db.rows.get("social_import_photos", [])
    sent = [photo for page in pages for photo in page]
    named = [row["source_photo_id"] for row in rows if row["source_photo_id"]]
    assert [row["ordinal"] for row in rows] == list(range(len(rows)))
    assert named == list(dict.fromkeys(photo for photo in sent if photo))
    assert len(rows) - len(named) == sent.count(None)


NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
moments = st.none() | st.integers(-90, 90).map(lambda days: NOW + timedelta(days=days, seconds=1))


@given(
    plan=st.sampled_from(PlanType),
    status=st.sampled_from(SubscriptionStatus),
    period_end=moments,
    trial_end=moments,
    naive=st.booleans(),
)
def test_a_paid_plan_needs_a_running_period(plan, status, period_end, trial_end, naive):
    if naive:
        period_end, trial_end = (at and at.replace(tzinfo=None) for at in (period_end, trial_end))
    result = SubscriptionService.effective_plan_type(plan, status, period_end, trial_end, now=NOW)

    assert result in (plan, PlanType.FREE)
    if result != PlanType.FREE:
        end = trial_end if status == SubscriptionStatus.TRIAL else period_end
        assert status in (SubscriptionStatus.TRIAL, SubscriptionStatus.ACTIVE)
        assert end is not None and end.replace(tzinfo=timezone.utc) > NOW
