"""
Shared response envelope used across the API: {"data": ..., "message": "OK"},
and the one rule for a null in a field whose model forbids it.
"""

from typing import Any, Collection, Dict, Generic, Iterable, Type, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class DataResponse(BaseModel, Generic[T]):
    """Generic wrapper for the {"data": ..., "message": "..."} envelope,
    so a route can declare `response_model=DataResponse[SomeModel]` and get
    real validation/OpenAPI docs on `data` without changing the envelope
    shape existing clients already parse."""

    data: T
    message: str = "OK"


def fill_nulls(model: Type[BaseModel], row: Dict[str, Any]) -> Dict[str, Any]:
    """``row`` with the default of ``model`` in place of a null.

    A field that may be null has the default None, and a required field has no
    default; both keep their value. Keys ``model`` does not name stay as sent.
    """
    fields = model.model_fields
    return {
        key: fields[key].get_default(call_default_factory=True)
        if value is None and key in fields and not fields[key].is_required()
        else value
        for key, value in row.items()
    }


def sent_fields(update: BaseModel, model: Type[BaseModel], null_resets: Collection[str] = ()) -> Dict[str, Any]:
    """The columns a partial update writes.

    A null clears a field that ``model`` lets be null. For any other field it
    means "not sent", because installed mobile builds send null for what their
    form does not show. Only the fields in ``null_resets`` go back to their
    default instead.
    """
    fields = model.model_fields
    sent = {
        key: value
        for key, value in update.model_dump(exclude_unset=True).items()
        if value is not None
        or key in null_resets
        or key not in fields
        or fields[key].get_default(call_default_factory=True) is None
    }
    return fill_nulls(model, sent)
