"""An explicit null in user settings or preferences, over HTTP.

Every column is nullable or has a default, so one stored null used to fail the
response model on that write and on every read after it.
"""

import pytest

from app.api.v1.deps import get_active_user_id
from app.models.user import (
    UserPreferencesBase,
    UserPreferencesUpdate,
    UserSettingsBase,
    UserSettingsUpdate,
)
from tests.factories.row_factories import NOW, uuid5

USER_ID = uuid5("user")
PREFERENCES = {
    "favorite_colors": ["red"],
    "preferred_styles": ["casual"],
    "liked_brands": ["acme"],
    "disliked_patterns": ["dots"],
    "preferred_occasions": ["work"],
    "color_temperature": "warm",
    "style_personality": "classic",
    "data_points_collected": 7,
}
SETTINGS = {
    "default_location": "Pune",
    "timezone": "Asia/Kolkata",
    "language": "hi",
    "language_explicit": True,
    "measurement_units": "metric",
    "notifications_enabled": False,
    "email_marketing": True,
    "dark_mode": True,
}
CASES = [
    pytest.param("preferences", field, UserPreferencesBase, id=f"preferences-{field}")
    for field in UserPreferencesUpdate.model_fields
] + [pytest.param("settings", field, UserSettingsBase, id=f"settings-{field}") for field in UserSettingsUpdate.model_fields]


@pytest.fixture(autouse=True)
def _signed_in(api_app):
    api_app.dependency_overrides[get_active_user_id] = lambda: USER_ID


def _seed(db, **overrides):
    db.rows["user_preferences"] = [{"user_id": USER_ID, "last_updated": NOW, **PREFERENCES}]
    db.rows["user_settings"] = [{"user_id": USER_ID, "created_at": NOW, "updated_at": NOW, **SETTINGS}]
    for table, values in overrides.items():
        db.rows[table][0].update(values)


def test_the_samples_cover_every_field_with_a_value_that_is_not_the_default():
    for sample, base, update in (
        (PREFERENCES, UserPreferencesBase, UserPreferencesUpdate),
        (SETTINGS, UserSettingsBase, UserSettingsUpdate),
    ):
        assert sample.keys() == base.model_fields.keys() == update.model_fields.keys()
        defaults = base().model_dump()
        assert all(sample[field] != defaults[field] for field in sample)


@pytest.mark.parametrize("name, field, base", CASES)
def test_a_null_resets_one_field_to_its_default(name, field, base, client, db):
    _seed(db)
    sample = PREFERENCES if name == "preferences" else SETTINGS
    expected = {**sample, field: base().model_dump()[field]}
    if field == "language":
        expected["language_explicit"] = False  # null language = follow the device

    put = client.put(f"/api/v1/users/{name}", json={field: None})
    get = client.get(f"/api/v1/users/{name}")

    assert (put.status_code, get.status_code) == (200, 200)
    stored = db.rows[f"user_{name}"][0]
    for source in (put.json()["data"], get.json()["data"], stored):
        assert {key: source[key] for key in sample} == expected


@pytest.mark.parametrize("name, field, base", CASES)
def test_a_row_that_already_holds_a_null_can_be_read(name, field, base, client, db):
    _seed(db, **{f"user_{name}": {field: None}})

    response = client.get(f"/api/v1/users/{name}")

    assert response.status_code == 200
    assert response.json()["data"][field] == base().model_dump()[field]


@pytest.mark.parametrize("name, field, base", CASES)
def test_a_write_to_a_row_that_already_holds_a_null_answers(name, field, base, client, db):
    _seed(db, **{f"user_{name}": {field: None}})
    other = "timezone" if name == "settings" and field != "timezone" else "default_location"
    if name == "preferences":
        other = "color_temperature" if field != "color_temperature" else "style_personality"

    response = client.put(f"/api/v1/users/{name}", json={other: "x"})

    assert response.status_code == 200
    assert response.json()["data"][field] == base().model_dump()[field]


def test_the_first_read_of_preferences_makes_a_row_that_later_reads_accept(client, db):
    """Postgres fills a timestamp that is left out, but stores an explicit null."""
    statuses = [client.get("/api/v1/users/preferences").status_code for _ in range(2)]

    assert statuses == [200, 200]
    assert "last_updated" not in db.rows["user_preferences"][0]


def test_a_preferences_row_without_a_timestamp_can_be_read(client, db):
    _seed(db, user_preferences={"last_updated": None})

    assert client.get("/api/v1/users/preferences").status_code == 200
