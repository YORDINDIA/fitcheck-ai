"""Storage keys: reading a key from a URL, ownership, and thumbnails."""

import pytest
from hypothesis import given, strategies as st

from app.core.config import settings
from app.core.storage_keys import (
    CANONICAL_CATEGORIES,
    PREVIEW_FOLDERS,
    is_owned_storage_key,
    key_from_path,
    mint_export_key,
    mint_key,
    mint_preview_key,
    parse_key,
    thumb_key_for,
)

users = st.uuids().map(str)
extensions = st.sampled_from(["jpg", "jpeg", "png", "webp", "gif", "avif", "bmp", "tif", "tiff", "heic", "heif"])


@st.composite
def minted_keys(draw):
    """``(owner, category, key)`` as the application mints them."""
    user, ext = draw(users), draw(extensions)
    if draw(st.booleans()):
        folder = draw(st.sampled_from(sorted(PREVIEW_FOLDERS)))
        return user, folder, mint_preview_key(folder, user, draw(st.sampled_from(["batch", "try-on"])), ext)
    category = draw(st.sampled_from(sorted(CANONICAL_CATEGORIES)))
    return user, category, mint_key(user, category, ext)


# The bucket of the day is part of every URL that was ever saved in a row.
buckets = st.one_of(st.just("current-bucket"), st.from_regex(r"[a-z][a-z0-9-]{2,30}", fullmatch=True)).filter(
    lambda name: name not in {"users", "public", "tmp", "generated"}
)


@given(minted=minted_keys(), bucket=buckets)
def test_every_saved_form_of_an_image_leads_back_to_its_key(minted, bucket):
    _, _, key = minted
    forms = [
        key,
        f"https://s3.example.com/{bucket}/{key}?X-Amz-Expires=604800&X-Amz-Signature=ab/cd",
        f"https://images.example.com/{key}",
        f"https://project.supabase.co/storage/v1/object/public/{bucket}/{key}",
    ]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, "OBJECT_STORAGE_BUCKET", "current-bucket")
        assert {key_from_path(form) for form in forms} == {key}


@given(minted=minted_keys())
def test_a_minted_key_parses_back_to_its_owner_and_category(minted):
    user, category, key = minted
    ref = parse_key(key)
    assert ref is not None, "the application minted a key that it does not serve"
    assert ref.user == user
    assert category in (ref.category, ref.folder)


@given(minted=minted_keys(), other=users, change=st.sampled_from(["prefix", "case", "dots", "space", "encoded"]))
def test_only_the_owner_owns_a_key(minted, other, change):
    user, _, key = minted
    assert is_owned_storage_key(key, user)
    if other != user:
        assert not is_owned_storage_key(key, other)
        disguised = {
            "prefix": f"{other}/{key}",
            "case": key.replace("users/", "Users/", 1),
            "dots": f"users/{other}/../{key.removeprefix('users/')}",
            "space": f" {key}",
            "encoded": key.replace("/", "%2f", 1),
        }[change]
        assert not is_owned_storage_key(disguised, other)
    assert not is_owned_storage_key(mint_export_key(user), user)


@given(minted=minted_keys())
def test_a_thumbnail_is_one_step_from_its_image(minted):
    user, category, key = minted
    thumb = thumb_key_for(key)
    assert (thumb is None) == (category in PREVIEW_FOLDERS)
    if thumb:
        assert parse_key(thumb).layout == "thumb"
        assert is_owned_storage_key(thumb, user)
        assert thumb_key_for(thumb) is None
