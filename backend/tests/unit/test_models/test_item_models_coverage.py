"""Residual branch coverage for app.models.item.

The sibling test_item_occasion_tags.py covers tag normalization through the
models; this file covers the remaining validators: tag-list input shapes
(None/str/scalar), the category/condition/price validation branches on
ItemCreate and ItemUpdate, the DECIMAL(10,2) price bounds, and the shared
colors/tags/seasonal_tags normalization.
"""

import pytest
from pydantic import ValidationError

from app.models.item import ItemCreate, ItemUpdate, normalize_tag_list
from app.models.user import UserUpdate
from app.services.profile_fields import profile_fields_from_metadata


def test_normalize_tag_list_none_returns_empty():
    assert normalize_tag_list(None) == []


def test_normalize_tag_list_string_becomes_single_tag():
    assert normalize_tag_list("Formal") == ["formal"]


def test_normalize_tag_list_scalar_non_string_is_wrapped():
    assert normalize_tag_list(42) == ["42"]


def test_item_create_accepts_valid_category_and_condition():
    item = ItemCreate(name="Shirt", category="TOPS", condition="clean", price=12.5)
    assert item.category == "tops"
    assert item.condition == "clean"


def test_item_create_rejects_invalid_category():
    with pytest.raises(ValidationError, match="Invalid category"):
        ItemCreate(name="Shirt", category="hovercraft")


def test_item_create_rejects_invalid_condition():
    with pytest.raises(ValidationError, match="Invalid condition"):
        ItemCreate(name="Shirt", category="tops", condition="sparkly")


def test_item_create_rejects_negative_price():
    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        ItemCreate(name="Shirt", category="tops", price=-1.0)


def test_item_create_allows_none_price():
    item = ItemCreate(name="Shirt", category="tops", price=None)
    assert item.price is None


def test_item_update_lowercases_provided_category():
    update = ItemUpdate(category="BOTTOMS")
    assert update.category == "bottoms"


def test_item_update_rejects_invalid_category():
    with pytest.raises(ValidationError, match="Invalid category"):
        ItemUpdate(category="hovercraft")


def test_item_update_keeps_none_category():
    assert ItemUpdate().category is None


def test_item_update_rejects_invalid_condition():
    with pytest.raises(ValidationError, match="Invalid condition"):
        ItemUpdate(condition="sparkly")


def test_item_update_keeps_none_condition():
    assert ItemUpdate().condition is None


def test_item_update_occasion_tags_none_is_preserved():
    update = ItemUpdate(occasion_tags=None)
    assert update.occasion_tags is None


# ---------------------------------------------------------------------------
# DECIMAL(10,2) price bounds (B3-05)
# ---------------------------------------------------------------------------


def test_item_create_rejects_infinite_price():
    with pytest.raises(ValidationError, match="finite"):
        ItemCreate(name="Shirt", category="tops", price=float("inf"))


def test_item_create_rejects_price_beyond_decimal_bounds():
    with pytest.raises(ValidationError, match="less than or equal to 99999999.99"):
        ItemCreate(name="Shirt", category="tops", price=1e8)


def test_item_create_accepts_max_decimal_price():
    item = ItemCreate(name="Shirt", category="tops", price=99_999_999.99)
    assert item.price == 99_999_999.99


def test_item_update_rejects_infinite_price():
    with pytest.raises(ValidationError, match="finite"):
        ItemUpdate(price=float("inf"))


def test_item_update_rejects_price_beyond_decimal_bounds():
    with pytest.raises(ValidationError, match="less than or equal to 99999999.99"):
        ItemUpdate(price=1e308)


# ---------------------------------------------------------------------------
# Shared tag-list normalization for colors/tags/seasonal_tags (B3-20)
# ---------------------------------------------------------------------------


def test_item_create_normalizes_colors_tags_seasonal_tags():
    item = ItemCreate(
        name="Shirt",
        category="tops",
        colors=[" Navy ", "navy", "", "RED"],
        tags=["  work", "Work", "", " "],
        seasonal_tags=["Summer", "summer", "winter"],
    )
    assert item.colors == ["navy", "red"]
    assert item.tags == ["work"]
    assert item.seasonal_tags == ["summer", "winter"]


def test_item_update_normalizes_tag_lists_and_keeps_none():
    update = ItemUpdate(colors=[" Blue ", "blue"], seasonal_tags=["Spring"], tags=None)
    assert update.colors == ["blue"]
    assert update.seasonal_tags == ["spring"]
    assert update.tags is None


def percent_encoded(text, layers):
    for _ in range(layers):
        text = "".join(f"%{ord(char):02x}" for char in text)
    return text


def _item(**fields):
    return ItemCreate(name="Tee", category="tops", **fields)


def _item_image(**fields):
    return _item(images=[{"image_url": "https://images.example.com/a.png", **fields}])


ADDRESSES = [
    (UserUpdate, "avatar_url"),
    (_item, "source_image_url"),
    (_item, "source_image_storage_path"),
    (_item_image, "image_url"),
    (_item_image, "thumbnail_url"),
    (_item_image, "storage_path"),
]


@pytest.mark.parametrize("build, field", ADDRESSES)
def test_an_address_may_be_long_but_not_endless(build, field):
    build(**{field: "https://images.example.com/" + "a" * 8_000})  # far above any signed URL
    with pytest.raises(ValidationError, match="at most"):
        build(**{field: "%25" * 20_000})


@pytest.mark.parametrize("build, field", ADDRESSES)
def test_an_address_the_storage_cleanup_cannot_read_is_refused(build, field):
    build(**{field: percent_encoded("a", 3)})
    with pytest.raises(ValidationError, match="percent-encoded more than 3 times"):
        build(**{field: percent_encoded("a", 4)})


def test_a_sign_in_leaves_out_an_avatar_the_storage_cleanup_cannot_read():
    assert profile_fields_from_metadata({"name": "Ada", "picture": percent_encoded("a", 4)}) == ("Ada", None)
