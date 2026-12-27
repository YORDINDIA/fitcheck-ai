"""A text that does not fit its column is refused with 422, not by the database.

Postgres answers ``value too long for type character varying(n)``, which the
client sees as a 500. The limits are read from the migrations.
"""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

import app
from app.api.v1.auth import RegisterRequest
from app.api.v1.calendar import CreateEventRequest, UpdateEventRequest
from app.api.v1.waitlist import WaitlistJoinRequest
from app.models.feedback import CreateFeedbackRequest
from app.models.gift import ComplimentaryGiftCreate, GiftUpdate, PaidGiftCheckoutCreate
from app.models.item import ItemCreate, ItemUpdate
from app.models.outfit import (
    OutfitCollectionCreate,
    OutfitCollectionUpdate,
    OutfitCreate,
    OutfitUpdate,
)
from app.models.social_import import SocialImportItemPatchRequest
from app.models.user import (
    BodyProfileCreate,
    BodyProfileUpdate,
    UserPreferencesUpdate,
    UserSettingsUpdate,
    UserUpdate,
)

MIGRATIONS = Path(app.__file__).resolve().parents[1] / "db" / "supabase" / "migrations"

# The request bodies whose fields are written to the columns of the same name.
# shared_outfits is absent: its route accepts the one visibility it knows.
WRITTEN_TO = {
    "body_profiles": (BodyProfileCreate, BodyProfileUpdate),
    "calendar_events": (CreateEventRequest, UpdateEventRequest),
    "gift_vouchers": (ComplimentaryGiftCreate, PaidGiftCheckoutCreate, GiftUpdate),
    "items": (ItemCreate, ItemUpdate),
    "outfit_collections": (OutfitCollectionCreate, OutfitCollectionUpdate),
    "outfits": (OutfitCreate, OutfitUpdate),
    "social_import_items": (SocialImportItemPatchRequest,),
    "support_tickets": (CreateFeedbackRequest,),
    "user_preferences": (UserPreferencesUpdate,),
    "user_settings": (UserSettingsUpdate,),
    "users": (UserUpdate, RegisterRequest),
    "waitlist": (WaitlistJoinRequest,),
}


def column_limits():
    """``{(table, column): n}`` for every VARCHAR(n) column, widened ones removed."""
    limits = {}
    for path in sorted(MIGRATIONS.glob("*.sql")):
        sql = re.sub(r"--[^\n]*", "", path.read_text())
        for table, body in re.findall(
            r"create\s+table\s+(?:if\s+not\s+exists\s+)?(?:public\.)?(\w+)\s*\((.*?)\n\s*\)\s*;", sql, re.I | re.S
        ):
            for name, size in re.findall(r"^\s*(\w+)\s+varchar\s*\((\d+)\)", body, re.I | re.M):
                limits[table, name] = int(size)
        for table, body in re.findall(
            r"alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?(?:public\.)?(\w+)(.*?);", sql, re.I | re.S
        ):
            for name, size in re.findall(
                r"add\s+column\s+(?:if\s+not\s+exists\s+)?(\w+)\s+varchar\s*\((\d+)\)", body, re.I
            ):
                limits[table, name] = int(size)
            for name in re.findall(r"alter\s+column\s+(\w+)\s+type\s+text", body, re.I):
                limits.pop((table, name), None)
    return limits


CASES = [
    pytest.param(model, column, size, id=f"{model.__name__}.{column}")
    for (table, column), size in sorted(column_limits().items())
    for model in WRITTEN_TO.get(table, ())
    if column in model.model_fields
]


def test_the_migrations_were_understood():
    assert len(CASES) > 50


@pytest.mark.parametrize("model, column, size", CASES)
def test_a_text_longer_than_its_column_is_refused(model, column, size):
    with pytest.raises(ValidationError) as refusal:
        model.model_validate({column: "x" * (size + 1)})
    assert column in {error["loc"][0] for error in refusal.value.errors()}
