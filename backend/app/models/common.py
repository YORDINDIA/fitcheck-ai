"""
Shared response envelope used across the API: {"data": ..., "message": "OK"},
and the one rule for a null in a field whose model forbids it.
"""

from typing import Annotated, Any, Collection, Dict, Generic, Iterable, Type, TypeVar

from pydantic import AfterValidator, BaseModel, Field

from app.core.storage_keys import percent_decoded

T = TypeVar("T")


class DataResponse(BaseModel, Generic[T]):
    """Generic wrapper for the {"data": ..., "message": "..."} envelope,
    so a route can declare `response_model=DataResponse[SomeModel]` and get
    real validation/OpenAPI docs on `data` without changing the envelope
    shape existing clients already parse."""

    data: T
    message: str = "OK"


# For an address a client writes into a TEXT column. The signed URLs that clients
# send back are about 450 characters long (migration 036).
MAX_URL_LENGTH = 16_384


def _readable(text: str) -> str:
    percent_decoded(text)  # raises ValueError for one that would stop every storage cleanup
    return text


StoredUrl = Annotated[str, Field(max_length=MAX_URL_LENGTH), AfterValidator(_readable)]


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
    """The columns a partial update writes, as JSON values: the database client
    cannot send a date.

    A null clears a field that ``model`` lets be null. For any other field it
    means "not sent", because installed mobile builds send null for what their
    form does not show. Only the fields in ``null_resets`` go back to their
    default instead.
    """
    fields = model.model_fields
    sent = {
        key: value
        for key, value in update.model_dump(mode="json", exclude_unset=True).items()
        if value is not None
        or key in null_resets
        or key not in fields
        or fields[key].get_default(call_default_factory=True) is None
    }
    return fill_nulls(model, sent)
