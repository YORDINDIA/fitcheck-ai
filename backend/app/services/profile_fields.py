"""Profile fields taken from OAuth provider metadata at first login.

Two paths create a profile at first login: ``oauth_sync`` in
``app/api/v1/auth.py`` and ``_provision_profile`` in ``app/api/v1/deps.py``.
Both call this helper, so the stored values and their length limits match.
"""

from collections.abc import Mapping
from typing import Any, Optional

from app.core.storage_keys import percent_decoded

FULL_NAME_MAX_LENGTH = 255  # public.users.full_name is VARCHAR(255), migration 001


def _first_text(*values: Any) -> Optional[str]:
    return next((value for value in values if isinstance(value, str) and value), None)


def profile_fields_from_metadata(
    user_metadata: Optional[Mapping[str, Any]],
    *,
    full_name: Optional[str] = None,
    avatar_url: Optional[str] = None,
) -> tuple[str, Optional[str]]:
    """Return ``(full_name, avatar_url)`` for a new profile row.

    Explicit values win over provider metadata. An empty value falls through to
    the next source, and so does one that is not text: providers fill the
    metadata, so any JSON type can stand there. Google sends ``name`` and ``picture`` where other providers
    send ``full_name`` and ``avatar_url``. A missing avatar stays ``None``. The
    name is cut to its column width. The avatar URL is kept whole, or left out
    when the storage cleanup could not read it.
    """
    metadata = user_metadata or {}
    name = _first_text(full_name, metadata.get("full_name"), metadata.get("name")) or ""
    picture = _first_text(avatar_url, metadata.get("avatar_url"), metadata.get("picture"))
    try:
        percent_decoded(picture or "")
    except ValueError:
        picture = None
    return (
        name[:FULL_NAME_MAX_LENGTH],
        picture,
    )
