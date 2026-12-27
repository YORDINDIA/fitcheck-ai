"""Which stored objects a cleanup may delete.

One rule for every cleanup (admin storage page, ``scripts/cleanup_temp_assets.py``
and ``scripts/storage_inventory.py``): an object may go only when it is old
enough AND no database row refers to it. Preview keys are no exception. A photo
import keeps its generated images under ``tmp/`` until the user has reviewed
them, which can take days.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, Iterator, List, Tuple

from app.core.storage_keys import THUMB_SUFFIX, key_from_path, percent_decoded
from app.utils.datetime_util import parse_utc_datetime

DEFAULT_MIN_AGE_HOURS = 24.0

# Every column that can hold a storage key, or a URL or JSON document that
# contains one. tests/unit/test_services/test_storage_cleanup.py reads the
# migrations and fails when a new column is neither here nor excluded there.
REFERENCE_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "blog_posts": ("content", "featured_image_url"),
    "extraction_jobs": ("items", "images"),
    "item_images": ("storage_path", "image_url", "thumbnail_url"),
    "items": ("source_image_storage_path", "source_image_url"),
    "outfit_generations": ("image_urls",),
    "outfit_images": ("storage_path", "image_url", "thumbnail_url", "generation_metadata"),
    "photoshoot_jobs": ("generated_images",),
    "social_import_items": (
        "generated_storage_path",
        "generated_image_url",
        "generated_thumbnail_url",
        "metadata",
    ),
    "social_import_jobs": ("metadata",),
    "social_import_photos": ("source_photo_url", "source_thumb_url", "metadata"),
    "support_tickets": ("attachment_storage_paths", "attachment_urls"),
    "users": ("avatar_url",),
}

# PostgREST answers at most 1,000 rows per request by default, and says nothing
# about the rest.
_PAGE_SIZE = 1000


class ReferencesUnavailable(Exception):
    """Some tables could not be read, so nothing may be deleted."""

    def __init__(self, failures: List[str]):
        super().__init__("; ".join(failures))
        self.failures = failures


class StorageReferences:
    """The storage objects that database rows refer to."""

    def __init__(self) -> None:
        # key -> [("table.column", row id)], for texts key_from_path can read
        self.rows: Dict[str, List[Tuple[str, str]]] = {}
        self._words: set[str] = set()

    def add(self, text: str, column: str, row_id: str) -> None:
        key = key_from_path(text)
        if key and "/" in key:
            self.rows.setdefault(key, []).append((column, row_id))
        try:
            self._words |= _name_words(text)
        except ValueError as e:
            raise ValueError(f"{column} of row {row_id}: {e}") from e

    def __contains__(self, key: str) -> bool:
        """True unless the file name of ``key`` is certainly in no row.

        The name is compared, not the key. That also finds an object whose row
        still holds the key from before the ``users/`` layout, and a key inside
        a signed URL, an article or a JSON text. Names are random, so an unused
        object is hardly ever kept by mistake.
        """
        name = key.rpartition("/")[2]
        try:
            return _name_words(name.rsplit(".", 1)[0]) <= self._words
        except ValueError:
            return True


def _name_words(text: str) -> set[str]:
    """The words of a text, percent-encoded and decoded.

    A thumbnail (``abc_thumb``) counts as its image (``abc``): they stay or go
    together.
    """
    return {word for form in percent_decoded(text) for word in re.findall(r"\w+", form.replace(THUMB_SUFFIX, ""))}


def _strings(value: Any) -> Iterator[str]:
    """Every string inside a column value, at any depth."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for name, nested in value.items():
            yield name
            yield from _strings(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _strings(nested)


def _read_rows(db: Any, table: str, columns: Iterable[str]) -> Iterator[Dict[str, Any]]:
    """Every row of a table. Paging by id stays correct while rows come and go."""
    last_id = None
    while True:
        query = db.table(table).select(", ".join(("id", *columns)))
        if last_id is not None:
            query = query.gt("id", last_id)
        page = query.order("id").limit(_PAGE_SIZE).execute().data or []
        if not page:
            return
        yield from page
        last_id = page[-1]["id"]


def read_storage_references(db: Any) -> StorageReferences:
    """Collect every reference to a stored object (blocking).

    Read them AFTER listing the bucket: an object listed first and referenced
    later is then still found. Raises ReferencesUnavailable when any table
    cannot be read, because a partial set makes live objects look unused.
    """
    references = StorageReferences()
    failures: List[str] = []
    for table, columns in REFERENCE_COLUMNS.items():
        try:
            for row in _read_rows(db, table, columns):
                for column in columns:
                    for text in _strings(row.get(column)):
                        references.add(text, f"{table}.{column}", str(row["id"]))
        except Exception as e:  # noqa: BLE001 - every failure is reported below
            failures.append(f"{table}: {e}")
    if failures:
        raise ReferencesUnavailable(failures)
    return references


def is_old_enough(modified: Any, min_age_hours: float, now: datetime) -> bool:
    """True when the object is at least that old. An unknown age never is."""
    modified_at = parse_utc_datetime(modified)
    if modified_at is None or min_age_hours == float("inf"):
        return False
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return modified_at <= now - timedelta(hours=min_age_hours)


def removable_keys(
    modified_by_key: Dict[str, Any],
    references: StorageReferences,
    *,
    now: datetime,
    min_age_hours: float = DEFAULT_MIN_AGE_HOURS,
) -> List[str]:
    """The keys that are both old enough and unreferenced, in the given order."""
    return [
        key
        for key, modified in modified_by_key.items()
        if key not in references and is_old_enough(modified, min_age_hours, now)
    ]
