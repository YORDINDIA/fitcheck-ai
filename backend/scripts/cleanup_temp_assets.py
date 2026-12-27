#!/usr/bin/env python3
"""
Delete temporary generated previews (the ``tmp/`` folder) from the bucket.

Temp previews are photoshoot, batch-extraction and social-import generated
images. Once nothing needs them they just sit in the bucket. This script is the
manual weekly cleanup (nothing schedules it): list every temp object, report it,
and with ``--delete`` remove those that are old enough and that no database row
refers to (``app/services/storage_cleanup.py`` holds the rule, shared with the
admin storage page).

Some temp objects ARE referenced. A social import keeps its generated images in
``tmp/`` until the user has reviewed them, which can take days, and the job rows
of batch extraction and photoshoots point at theirs. Those rows stay when the
job ends, so its images are kept until the owner decides on a retention period.

The top-level ``tmp/`` folder (``tmp/{user_id}/{source}/...``) means every
temp preview in the bucket shares ONE common prefix; the script also
recognises the pre-migration per-user layout (``{user_id}/tmp/{source}/...``)
so it stays useful whether or not ``scripts/migrate_temp_keys_layout.py`` has
been run — the migration is optional, not a prerequisite for cleanup.

=============================================================================
USAGE (weekly routine: dry-run, review, then --delete)
=============================================================================

    cd backend && source .venv/bin/activate
    python scripts/cleanup_temp_assets.py                     # dry-run report
    python scripts/cleanup_temp_assets.py --delete            # actually delete
    python scripts/cleanup_temp_assets.py --source photoshoot --delete
    python scripts/cleanup_temp_assets.py --min-age-hours 48  # keep more

=============================================================================
SAFETY GUARANTEES
=============================================================================

1) DRY-RUN FIRST. Without ``--delete`` the script performs no writes at all.

2) ONLY temp previews are ever deleted. A key must match the ``tmp/`` layouts
   exactly (``tmp/{user}/{source}/{32hex}.{ext}`` or the legacy
   ``{user}/tmp/{source}/{32hex}.{ext}``). Canonical item/outfit/avatar/source
   images never match and are never touched.

3) REFERENCED OBJECTS STAY, whatever their age and whatever the flags. If any
   table cannot be read, the run exits with code 2 and deletes nothing.
   It exits with code 1 when some deletes failed.

4) RECENT OBJECTS STAY. Only objects older than ``--min-age-hours`` (default 24)
   go. ``--min-age-hours 0`` drops the age window; an object whose age is
   unknown stays even then.

5) ``generated/`` IS NEVER DELETED HERE. User-requested saves (try-on, outfit,
   product renders) are kept by policy — ``scripts/storage_inventory.py``
   applies its 30-day generated window to those.

6) AUDIT LOG. Every deleted key is appended to ``AUDIT_FILE`` (JSONL), and every
   key the provider refused to delete as ``delete_failed``.

Env: AUDIT_FILE (default backend/logs/temp_cleanup.jsonl), MIN_AGE_HOURS.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

# Make the backend package importable when run from the backend dir.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import _env, _utc_now_iso, age_hours, list_keys_with_mtime  # noqa: E402
from app.db.connection import SupabaseDB  # noqa: E402
from app.services.object_storage import (  # noqa: E402
    close_storage_backend,
    get_storage_backend,
)
from app.services.storage_cleanup import (  # noqa: E402
    DEFAULT_MIN_AGE_HOURS,
    ReferencesUnavailable,
    read_storage_references,
    removable_keys,
)


# All three layouts, one regex: the source segment is index 2 in the two
# legacy shapes (``tmp/{user}/{source}/...`` and ``{user}/tmp/{source}/...``)
# and index 3 in the current ``users/{user}/tmp/{source}/...`` layout.
_TMP_KEY_RE = re.compile(
    r"^(?:tmp/[^/\\]+/[^/\\]+|[^/\\]+/tmp/[^/\\]+|"
    r"users/[^/\\]+/tmp/[^/\\]+)/"
    r"[0-9a-f]{32}\.(?:jpg|jpeg|png|webp|gif|avif)$"
)


def temp_source(key: str) -> str:
    """The source subfolder of a temp key (``photoshoot``, ``batch``, ...)."""
    if key.startswith("users/"):
        return key.split("/")[3]
    return key.split("/")[2]


async def _run(
    delete: bool,
    audit_path: Path,
    min_age_hours: float,
    source: Optional[str],
) -> int:
    backend = get_storage_backend()
    try:
        print("Listing bucket objects (with mtime for age gating)...")
        mtime_map = await list_keys_with_mtime(backend)
        print(f"  {len(mtime_map)} object(s) in bucket")

        temp_keys = sorted(
            key for key in mtime_map if _TMP_KEY_RE.fullmatch(key)
        )
        if source:
            temp_keys = [key for key in temp_keys if temp_source(key) == source]
        print(f"  {len(temp_keys)} temp preview object(s) found")

        if not temp_keys:
            print("\nNo temp preview objects to clean.")
            return 0

        by_source: Dict[str, int] = {}
        for key in temp_keys:
            by_source[temp_source(key)] = by_source.get(temp_source(key), 0) + 1
        print("  by source:")
        for src, count in sorted(by_source.items()):
            print(f"    {src:<24} count={count}")

        try:
            references = read_storage_references(SupabaseDB.get_service_client())
        except ReferencesUnavailable as e:
            print(f"ERROR: {e}. Stopping, nothing was deleted.", file=sys.stderr)
            return 2

        now = datetime.now(timezone.utc)
        deletable = removable_keys(
            {key: mtime_map[key] for key in temp_keys},
            references,
            now=now,
            min_age_hours=min_age_hours,
        )
        referenced = sum(key in references for key in temp_keys)
        protected = len(temp_keys) - len(deletable)
        print(
            f"  {len(deletable)} deletable, {protected} protected "
            f"({referenced} referenced, the rest younger than {min_age_hours}h)"
        )

        if not delete:
            print(
                f"\nDRY-RUN: {len(deletable)} temp object(s) would be deleted"
                f" ({protected} protected). Re-run with --delete to remove."
            )
            return 0

        if not deletable:
            print("\nNo deletable temp objects.")
            return 0

        audit_path.parent.mkdir(parents=True, exist_ok=True)
        deleted = set(await backend.delete_many(deletable))
        with audit_path.open("a", encoding="utf-8") as fh:
            for key in deletable:
                fh.write(
                    json.dumps(
                        {
                            "ts": _utc_now_iso(),
                            "action": "delete" if key in deleted else "delete_failed",
                            "key": key,
                            "source": temp_source(key),
                            "age_hours": age_hours(mtime_map.get(key), now),
                        },
                        separators=(",", ":"),
                    )
                    + "\n"
                )
        print(f"\n  deleted={len(deleted)}  failed={len(deletable) - len(deleted)}  audit={audit_path}")
        return 1 if len(deleted) < len(deletable) else 0
    finally:
        await close_storage_backend()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Delete temporary generated previews (tmp/ folder) from "
        "the configured bucket (dry-run by default)."
    )
    parser.add_argument(
        "--delete",
        action="store_true",
        help="Actually delete the temp objects (default is dry-run).",
    )
    parser.add_argument(
        "--source",
        default=None,
        help="Only touch one source subfolder (e.g. photoshoot, batch, "
        "social-import).",
    )
    parser.add_argument(
        "--min-age-hours",
        type=float,
        default=float(_env("MIN_AGE_HOURS", str(DEFAULT_MIN_AGE_HOURS))),
        help="Only delete objects older than this many hours (default 24, 0 = "
        "no age window). Referenced objects always stay.",
    )
    parser.add_argument(
        "--audit-file",
        default=_env("AUDIT_FILE", "backend/logs/temp_cleanup.jsonl"),
        help="JSONL audit log path for deleted keys.",
    )
    args = parser.parse_args()

    mode = "LIVE (delete)" if args.delete else "DRY-RUN"
    print(f"[{mode}] temp preview cleanup")
    print(f"  target       = {get_storage_backend().endpoint_url}/{get_storage_backend().bucket}")
    print(f"  source       = {args.source or '(all)'}")
    print(f"  min_age_hours= {args.min_age_hours}")
    print(f"  audit_file   = {args.audit_file}")
    print()

    return asyncio.run(
        _run(
            delete=args.delete,
            audit_path=Path(args.audit_file),
            min_age_hours=args.min_age_hours,
            source=args.source,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
