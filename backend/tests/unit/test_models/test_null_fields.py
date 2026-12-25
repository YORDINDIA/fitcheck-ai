"""``fill_nulls`` and ``sent_fields``: the one rule for nulls in partial updates."""

from typing import List, Optional

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, Field, TypeAdapter

from app.models.common import fill_nulls, sent_fields
from app.models.item import ItemBase, ItemUpdate, sent_item_fields
from app.models.outfit import OUTFIT_NULL_RESETS, OutfitBase, OutfitResponse, OutfitUpdate
from app.models.user import UserPreferences, UserSettings

READ_MODELS = (ItemBase, OutfitResponse, UserPreferences, UserSettings)


@pytest.mark.parametrize("model", READ_MODELS)
def test_a_null_is_replaced_exactly_where_the_model_forbids_it(model):
    filled = fill_nulls(model, dict.fromkeys(model.model_fields))

    for name, info in model.model_fields.items():
        if info.is_required():
            assert filled[name] is None, name
        else:
            TypeAdapter(info.annotation).validate_python(filled[name])
            if info.default_factory is None:
                assert filled[name] == info.default, name
            else:
                assert filled[name] is not None, name


def test_filled_lists_are_not_shared_between_rows():
    first, second = (fill_nulls(ItemBase, {"tags": None}) for _ in range(2))
    first["tags"].append("x")
    assert second["tags"] == []


@given(st.dictionaries(st.text() | st.sampled_from(sorted(ItemBase.model_fields)), st.none() | st.integers()))
@settings(max_examples=200, deadline=None)
def test_only_nulls_change_and_a_second_pass_changes_nothing(row):
    filled = fill_nulls(ItemBase, row)
    assert filled.keys() == row.keys()
    assert all(filled[key] == value for key, value in row.items() if value is not None)
    assert all(filled[key] is None for key in row.keys() - ItemBase.model_fields.keys() if row[key] is None)
    assert fill_nulls(ItemBase, filled) == filled


@pytest.mark.parametrize(
    "sent",
    [
        sent_item_fields(ItemUpdate(**dict.fromkeys(ItemUpdate.model_fields))),
        sent_fields(
            OutfitUpdate(**dict.fromkeys(OutfitUpdate.model_fields)), OutfitBase, OUTFIT_NULL_RESETS
        ),
    ],
    ids=["item", "outfit"],
)
def test_an_update_of_only_nulls_sends_no_required_field_and_no_flag(sent):
    assert not sent.keys() & {"name", "category", "condition", "item_ids", "is_favorite", "is_draft", "is_public"}
    assert all(value in (None, []) for value in sent.values())


class _Read(BaseModel):
    required: str
    flag: bool = True
    labels: List[str] = Field(default_factory=list)
    note: Optional[str] = None


class _Change(BaseModel):
    required: Optional[str] = None
    flag: Optional[bool] = None
    labels: Optional[List[str]] = None
    note: Optional[str] = None
    links: Optional[List[str]] = None


@pytest.mark.parametrize(
    "resets, written",
    [
        ((), {"note": None, "links": None}),
        (("labels",), {"note": None, "links": None, "labels": []}),
        (("flag",), {"note": None, "links": None, "flag": True}),
    ],
)
def test_a_null_is_not_sent_where_the_model_forbids_it_unless_it_resets(resets, written):
    assert sent_fields(_Change(**dict.fromkeys(_Change.model_fields)), _Read, resets) == written


def test_fields_that_were_not_sent_are_not_written():
    assert sent_item_fields(ItemUpdate()) == {}
    assert sent_item_fields(ItemUpdate(tags=[], size=None)) == {"tags": [], "size": None}
