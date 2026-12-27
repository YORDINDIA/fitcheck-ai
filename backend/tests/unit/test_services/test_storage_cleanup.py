"""What a cleanup may delete: only objects that are old and that no row refers to."""

import json
import re
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from urllib.parse import quote

import pytest
from hypothesis import given, settings as hypothesis_settings, strategies as st

from app.core.config import settings
from app.services import admin_service
from app.services.storage_cleanup import (
    DEFAULT_MIN_AGE_HOURS,
    REFERENCE_COLUMNS,
    ReferencesUnavailable,
    StorageReferences,
    read_storage_references,
    removable_keys,
)
from tests.utils.fake_db import FakeDB
from tests.utils.migrations import MIGRATIONS, column_types, parse_columns

USER = "11111111-1111-1111-1111-111111111111"
NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)

# Columns that look as if they could hold a storage key, and why they cannot.
NOT_STORAGE = {
    "audit_events.payload": "record of an admin action; nothing is loaded from it",
    "body_profiles.body_shape": "label",
    "calendar_events.attendees": "people",
    "item_colors.color_hsl": "numbers",
    "items.colors": "labels",
    "items.materials": "labels",
    "items.occasion_tags": "labels",
    "items.seasonal_tags": "labels",
    "items.tags": "labels",
    "mcp_oauth_clients.redirect_uris": "addresses of other apps",
    "outfits.tags": "labels",
    "photoshoot_jobs.failed_indices": "numbers",
    "photoshoot_jobs.image_failures": "index and error text",
    "photoshoot_jobs.usage": "counters",
    "recommendation_logs.feedback": "ratings",
    "shared_outfits.share_url": "address of a page",
    "social_import_events.payload": "replay of what social_import_items and _photos hold",
    "social_import_items.bounding_box": "numbers",
    "social_import_items.colors": "labels",
    "social_import_jobs.normalized_url": "address of a social profile",
    "social_import_jobs.source_url": "address of a social profile",
    "social_import_photos.source_photo_id": "id given by the social network",
    "support_tickets.device_info": "device and app version",
    "trips.activities": "labels",
    "user_ai_settings.provider_configs": "AI provider settings",
    "user_preferences.disliked_patterns": "labels",
    "user_preferences.favorite_colors": "labels",
    "user_preferences.liked_brands": "labels",
    "user_preferences.preferred_occasions": "labels",
    "user_preferences.preferred_styles": "labels",
}


# Names, states, ids and texts of people. Nothing in the app shows a stored image from them.
PLAIN = {
    "apple_iap_events": "event_type last_error notification_id signed_type status",
    "audit_events": "action entity_id entity_type ip user_agent",
    "blog_posts": "author author_title category emoji excerpt keywords read_time slug title",
    "body_profiles": "name skin_tone",
    "calendar_connections": "access_token auth_code email provider refresh_token",
    "calendar_events": "description event_type external_event_id location title",
    "challenges": "description name prize rules",
    "extraction_jobs": "error_message id job_type status",
    "gift_entitlement_grants": "revoke_reason status",
    "gift_vouchers": "admin_note client_request_id currency from_name message occasion occasion_greeting payment_failure_reason "
    "payment_status recipient_email source status stripe_checkout_session_id stripe_customer_id stripe_payment_intent_id to_name",
    "google_rtdn_events": "event_type last_error message_id status",
    "item_colors": "primary_color secondary_color",
    "items": "brand category client_request_id condition material name "
    "notes pattern purchase_location size style sub_category",
    "mcp_oauth_auth_codes": "challenge_method client_id code_challenge code_hash redirect_uri scope txn_state",
    "mcp_oauth_clients": "client_id client_name scope",
    "mcp_oauth_refresh_tokens": "client_id scope token_hash",
    "outfit_collections": "description name",
    "outfit_generations": "error lighting pose status",
    "outfit_images": "client_request_id generation_type lighting pose",
    "outfit_wear_history": "notes",
    "outfits": "description item_ids name occasion season style",
    "photoshoot_jobs": "aspect_ratio custom_prompt error_message id session_id status use_case",
    "promo_codes": "code plan_type",
    "promo_redemptions": "plan_type",
    "recommendation_logs": "items_clicked items_saved items_shown items_worn recommendation_type",
    "referral_codes": "code",
    "share_feedback": "comment",
    "shared_outfits": "caption visibility",
    "social_import_auth_sessions": "auth_type encrypted_session_blob",
    "social_import_events": "event_type",
    "social_import_items": "brand category detailed_description generation_error material "
    "name pattern status sub_category temp_id",
    "social_import_jobs": "error_message platform status",
    "social_import_photos": "error_message status",
    "stripe_webhook_events": "event_id event_type last_error status",
    "subscriptions": "apple_original_transaction_id billing_product_id billing_provider google_order_id "
    "google_purchase_token plan_type status stripe_customer_id stripe_subscription_id",
    "support_tickets": "app_platform app_version category contact_email description internal_notes status subject",
    "trips": "destination name weather_expectation",
    "user_achievements": "achievement_id",
    "user_ai_settings": "default_provider",
    "user_preferences": "color_temperature style_personality",
    "user_settings": "default_location language measurement_units timezone",
    "users": "birth_place email full_name gender referred_by_code role",
    "waitlist": "email full_name source",
}
# These types cannot hold a key. Any other type, also one nobody used yet, is asked about.
KEYLESS_TYPES = set(
    "BIGINT BIGSERIAL BOOLEAN BYTEA DATE DECIMAL DOUBLE INTEGER SMALLINT TIME TIMESTAMP TIMESTAMPTZ UUID".split()
)


def unexplained(types):
    """The columns that can hold a key and that nobody has read or excluded."""
    covered = {f"{table}.{column}" for table, names in REFERENCE_COLUMNS.items() for column in names}
    plain = {f"{table}.{column}" for table, names in PLAIN.items() for column in names.split()}
    known = covered | plain | NOT_STORAGE.keys()
    assert len(known) == len(covered) + len(plain) + len(NOT_STORAGE), "a column is listed twice"
    assert known <= types.keys(), "a listed column does not exist"
    return {name for name, kind in types.items() if kind not in KEYLESS_TYPES} - known


def test_every_column_that_can_hold_a_key_is_read_or_excluded():
    assert unexplained(column_types()) == set()


@pytest.mark.parametrize(
    "sql, column",
    [
        ("ALTER TABLE outfits ADD COLUMN cover TEXT;", "outfits.cover"),
        ("ALTER TABLE public.outfits ADD COLUMN IF NOT EXISTS renders TEXT[] DEFAULT '{}';", "outfits.renders"),
        ("ALTER TABLE users ADD COLUMN age INT4, ADD COLUMN banner VARCHAR(500);", "users.banner"),
        ("alter table outfits add cover text", "outfits.cover"),
        ("ALTER TABLE outfits ADD COLUMN pages\n    JSONB NOT NULL DEFAULT '[]';", "outfits.pages"),
        ("ALTER TABLE outfits ADD COLUMN parts UUID[];", "outfits.parts"),
        ("CREATE TABLE looks (id uuid, image_url TEXT);", "looks.image_url"),
        ("CREATE TABLE IF NOT EXISTS looks (\n  id UUID,\n  size NUMERIC(4, 2) CHECK (size > 0),\n  img TEXT);", "looks.img"),
        ('CREATE TABLE public."looks" ("cover" looks_cover);', "looks.cover"),
    ],
)
def test_a_new_column_is_noticed_however_it_is_written(sql, column):
    sources = [path.read_text() for path in sorted(MIGRATIONS.glob("*.sql"))]

    assert column in unexplained(parse_columns([*sources, sql])[0])


def test_a_renamed_column_is_noticed():
    types, not_null = parse_columns(
        ["CREATE TABLE t (a TEXT NOT NULL, b TEXT, c TEXT, PRIMARY KEY (a));", "ALTER TABLE t RENAME COLUMN a TO x;",
         "ALTER TABLE t RENAME b TO y; ALTER TABLE t DROP COLUMN c, ALTER COLUMN y SET NOT NULL;"]
    )
    assert types == {"t.x": "TEXT", "t.y": "TEXT"}
    assert not_null == {"t.x", "t.y"}


COLUMNS = [f"{table}.{column}" for table, names in REFERENCE_COLUMNS.items() for column in names]
BUCKET_FORMS = [
    lambda key: key,
    lambda key: f"https://s3.example.com/{settings.OBJECT_STORAGE_BUCKET}/{key}?X-Amz-Signature=abc",
    lambda key: f"https://s3.example.com/a-bucket-from-before/{key}?X-Amz-Signature=abc",
    lambda key: f"https://images.example.com/{key}",
    lambda key: f"HTTPS://images.example.com/{quote(key)}",
    lambda key: f"https://p.supabase.co/storage/v1/object/sign/a-bucket/{quote(key)}?token=abc",
    lambda key: f"/{key}",
    lambda key: quote(key, safe=""),
    lambda key: quote(quote(key, safe="")),
    lambda key: f"Read this.\n![a coat](https://images.example.com/{quote(key)}) And this.",
    lambda key: json.dumps([{"url": key}]),
    # Keys from before the users/ layout: {user}/items/..., {user}/tmp/... and tmp/{user}/...
    lambda key: key.removeprefix("users/"),
    lambda key: re.sub(r"^users/([^/]+)/tmp/", r"tmp/\1/", key),
]
SHAPES = [lambda text: text, lambda text: [text], lambda text: [{"images": [{"url": text}], "n": 1}], lambda text: {text: True}]
NAMES = ["{:032x}", "item_{:08x}", "old photo (x{})"]
FOLDERS = ["tmp/social-import", "tmp/batch", "tmp/photoshoot", "items", "sources", "avatars"]

stored_objects = st.lists(
    st.fixed_dictionaries(
        {
            "folder": st.sampled_from(FOLDERS),
            "name": st.sampled_from(NAMES),
            "age_hours": st.none() | st.floats(0, 2000),
            "referenced_by": st.none() | st.sampled_from(COLUMNS),
            "form": st.sampled_from(BUCKET_FORMS),
            "shape": st.sampled_from(SHAPES),
            "thumb": st.booleans(),
        }
    ),
    max_size=12,
)


def key_of(number, folder, suffix=".png", name=NAMES[0]):
    return f"users/{USER}/{folder}/{name.format(number)}{suffix}"


def modified(age_hours):
    return None if age_hours is None else (NOW - timedelta(hours=age_hours)).isoformat()


@hypothesis_settings(max_examples=150, deadline=None)
@given(objects=stored_objects, min_age=st.sampled_from([0, 2, DEFAULT_MIN_AGE_HOURS]))
def test_cleanup_never_takes_a_referenced_or_young_object(objects, min_age):
    tables, bucket, expected = {}, {}, set()
    for number, spec in enumerate(objects):
        keys = [key_of(number, spec["folder"], name=spec["name"])]
        if spec["thumb"]:
            keys.append(key_of(number, spec["folder"], "_thumb.webp", spec["name"]))
        bucket |= {key: modified(spec["age_hours"]) for key in keys}
        if spec["referenced_by"]:
            table, column = spec["referenced_by"].split(".")
            row = {"id": f"{number:04d}", column: spec["shape"](spec["form"](keys[0]))}
            tables.setdefault(table, []).append(row)
        elif spec["age_hours"] is not None and spec["age_hours"] >= min_age:
            expected |= set(keys)

    removable = removable_keys(
        bucket, read_storage_references(FakeDB(tables)), now=NOW, min_age_hours=min_age
    )

    assert set(removable) == expected


@pytest.mark.parametrize("table", sorted(REFERENCE_COLUMNS))
def test_a_table_that_cannot_be_read_stops_the_cleanup(table):
    class BrokenDB(FakeDB):
        def table(self, name):
            if name == table:
                raise RuntimeError("gateway timeout")
            return super().table(name)

    with pytest.raises(ReferencesUnavailable, match=table):
        read_storage_references(BrokenDB({}))


def test_references_are_read_past_the_first_page():
    rows = [{"id": f"{n:05d}", "generated_storage_path": key_of(n, "tmp/batch")} for n in range(2100)]

    references = read_storage_references(FakeDB({"social_import_items": rows}))

    assert all(row["generated_storage_path"] in references for row in rows)


class Bucket:
    """Object storage as the admin cleanup sees it."""

    def __init__(self, objects, truncated=False, refused=()):
        self.objects, self.truncated, self.refused = dict(objects), truncated, refused

    async def list(self, max_pages):
        items = [{"key": key, "size": 10, "last_modified": at} for key, at in self.objects.items()]
        return {"items": items, "count": len(items), "truncated": self.truncated}

    async def delete(self, keys):
        deleted = [key for key in keys if key not in self.refused]
        for key in deleted:
            del self.objects[key]
        return deleted


async def run_admin_cleanup(bucket, db):
    with (
        patch.object(settings, "OBJECT_STORAGE_ENDPOINT", "https://s3.example.com"),
        patch("app.services.storage_service.StorageService.list_temp_objects", new=bucket.list),
        patch("app.services.storage_service.StorageService.delete_temp_objects", new=bucket.delete),
    ):
        return await admin_service.storage_temp_cleanup(db)


@pytest.mark.asyncio
async def test_admin_cleanup_keeps_an_import_that_waits_for_review():
    waiting, leftover, fresh = (key_of(n, "tmp/social-import") for n in range(3))
    long_ago, just_now = datetime(2020, 1, 1, tzinfo=timezone.utc), datetime.now(timezone.utc)
    bucket = Bucket({waiting: long_ago, leftover: long_ago, fresh: just_now})
    db = FakeDB({"social_import_items": [{"id": "i1", "generated_storage_path": waiting}]})

    result = await run_admin_cleanup(bucket, db)

    assert set(bucket.objects) == {waiting, fresh}
    assert result == {
        "deleted": 1, "failed": 0, "bytes_freed": 10, "remaining": 0, "truncated": False, "scan_truncated": False
    }


@pytest.mark.asyncio
async def test_repeating_the_admin_cleanup_comes_to_an_end(monkeypatch):
    monkeypatch.setattr(admin_service, "TEMP_DELETE_MAX_OBJECTS", 2)
    long_ago = datetime(2020, 1, 1, tzinfo=timezone.utc)
    kept = [key_of(n, "tmp/batch") for n in range(3)]
    bucket = Bucket({key_of(n, "tmp/batch"): long_ago for n in range(8)})
    db = FakeDB({"extraction_jobs": [{"id": "j1", "items": [{"path": key} for key in kept]}]})

    results = [await run_admin_cleanup(bucket, db) for _ in range(4)]

    assert [(r["deleted"], r["remaining"], r["truncated"]) for r in results] == [
        (2, 3, True),
        (2, 1, True),
        (1, 0, False),
        (0, 0, False),
    ]
    assert sorted(bucket.objects) == kept


@pytest.mark.asyncio
async def test_admin_cleanup_deletes_nothing_when_references_are_unknown():
    class BrokenDB(FakeDB):
        def table(self, name):
            raise RuntimeError("gateway timeout")

    bucket = Bucket({key_of(1, "tmp/batch"): datetime(2020, 1, 1, tzinfo=timezone.utc)})
    bucket.delete = AsyncMock()

    with pytest.raises(ReferencesUnavailable):
        await run_admin_cleanup(bucket, BrokenDB())

    bucket.delete.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("files, kept, again", [(3, 3, False), (3, 2, True), (0, 0, False)])
async def test_a_scan_that_was_cut_short_is_reported(files, kept, again):
    # Another call helps only when this one made room for files behind the cut.
    keys = [key_of(n, "tmp/batch") for n in range(files)]
    bucket = Bucket(dict.fromkeys(keys, datetime(2020, 1, 1, tzinfo=timezone.utc)), truncated=True)
    db = FakeDB({"extraction_jobs": [{"id": "j1", "items": keys[:kept]}]})

    result = await run_admin_cleanup(bucket, db)

    assert (result["scan_truncated"], result["truncated"]) == (True, again)


@pytest.mark.asyncio
async def test_a_refused_delete_is_counted_and_frees_nothing():
    keys = [key_of(n, "tmp/batch") for n in range(3)]
    bucket = Bucket(dict.fromkeys(keys, datetime(2020, 1, 1, tzinfo=timezone.utc)), refused={keys[1]})

    result = await run_admin_cleanup(bucket, FakeDB())

    assert set(bucket.objects) == {keys[1]}
    assert (result["deleted"], result["failed"], result["bytes_freed"]) == (2, 1, 20)


@pytest.mark.asyncio
async def test_a_call_that_deleted_nothing_does_not_ask_for_another(monkeypatch):
    monkeypatch.setattr(admin_service, "TEMP_DELETE_MAX_OBJECTS", 2)
    keys = [key_of(n, "tmp/batch") for n in range(4)]
    bucket = Bucket(dict.fromkeys(keys, datetime(2020, 1, 1, tzinfo=timezone.utc)), refused=keys[:2])

    result = await run_admin_cleanup(bucket, FakeDB())

    assert (result["deleted"], result["failed"], result["remaining"], result["truncated"]) == (0, 2, 2, False)


def test_an_object_whose_name_has_no_words_is_never_removed():
    bucket = {f"users/{USER}/items/{name}": modified(5000) for name in ("---.png", ".png", "")}

    assert removable_keys(bucket, read_storage_references(FakeDB()), now=NOW) == []


@pytest.mark.parametrize("bomb", ["%" + "25" * 50_000 + "41", "%25" * 33_000, "%2" * 50_000, "%" * 100_000])
def test_a_long_text_of_nested_encoding_is_read_at_once(bomb):
    key = key_of(1, "items")
    folded = bomb[:-2] + key.replace("/", "%2F")
    started = time.perf_counter()

    db = FakeDB({"items": [{"id": "1", "source_image_url": folded}]})
    assert key in read_storage_references(db)

    assert time.perf_counter() - started < 2


def encoded(text, layers):
    """Every character encoded, so that folding "%25" does not remove a layer."""
    for _ in range(layers):
        text = "".join(f"%{ord(char):02x}" for char in text)
    return text


def test_a_few_mixed_layers_are_still_read():
    row = {"id": "1", "source_image_url": encoded("abc", 3)}

    assert f"users/{USER}/items/abc.png" in read_storage_references(FakeDB({"items": [row]}))


def test_an_encoding_with_too_many_layers_stops_the_cleanup():
    text = encoded("a", 4)
    with pytest.raises(ReferencesUnavailable, match="items: items.source_image_url of row 7: percent-encoded"):
        read_storage_references(FakeDB({"items": [{"id": "7", "source_image_url": text}]}))
    assert f"users/{USER}/items/{text}.png" in StorageReferences()


def test_an_image_of_which_only_the_thumbnail_is_referenced_stays():
    row = {"id": "1", "thumbnail_url": key_of(1, "items", "_thumb.webp")}

    assert key_of(1, "items") in read_storage_references(FakeDB({"item_images": [row]}))


def test_only_a_path_is_listed_as_a_referenced_key():
    # The inventory counts these keys and looks for the missing ones.
    references = StorageReferences()
    for text in ("completed", "red coat", "", "users/u1/items/a.png"):
        references.add(text, "extraction_jobs.items", "j1")
    assert references.rows == {"users/u1/items/a.png": [("extraction_jobs.items", "j1")]}
