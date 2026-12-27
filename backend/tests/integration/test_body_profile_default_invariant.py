"""A user with body profiles has exactly one default, and the users row links it.

Drives the real routes in concurrent batches, plus a crash after each write.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Dict, List

import pytest
from hypothesis import given, settings as hypothesis_settings, strategies as st

from app.api.v1 import users as users_module
from app.core.exceptions import BodyProfileNotFoundError, DatabaseError
from app.services import user_service
from app.models.user import BodyProfileCreate, BodyProfileUpdate
from tests.factories.row_factories import body_profile_row, user_row, uuid5
from tests.utils.fake_db import FakeBuilder, FakeDB

USER = uuid5("user")
PROFILES = [uuid5(f"profile {i}") for i in range(3)]

FULL = {
    "name": "Me",
    "height_cm": 170,
    "weight_kg": 60,
    "body_shape": "rectangle",
    "skin_tone": "medium",
}


def _new_db(user_id: str) -> FakeDB:
    return FakeDB(rows={"users": [user_row(id=user_id, body_profile_id=None)], "body_profiles": []})


def _defaults(db: FakeDB) -> List[str]:
    return [p["id"] for p in db.rows["body_profiles"] if p["is_default"]]


def _assert_invariant(db: FakeDB) -> None:
    defaults = _defaults(db)
    assert len(defaults) == (1 if db.rows["body_profiles"] else 0)
    assert db.rows["users"][0]["body_profile_id"] == (defaults[0] if defaults else None)


async def _run(op: Dict[str, Any], user_id: str, db: FakeDB) -> None:
    profiles = db.rows["body_profiles"]
    target = profiles[op["target"] % len(profiles)]["id"] if profiles else uuid.uuid4()
    try:
        if op["kind"] == "create":
            await users_module.create_body_profile(
                BodyProfileCreate(**FULL, is_default=bool(op["is_default"])), user_id=user_id, db=db
            )
        elif op["kind"] == "update":
            await users_module.update_body_profile(
                uuid.UUID(str(target)),
                BodyProfileUpdate(is_default=op["is_default"]),
                user_id=user_id,
                db=db,
            )
        elif op["kind"] == "delete":
            await users_module.delete_body_profile(uuid.UUID(str(target)), user_id=user_id, db=db)
        else:
            await users_module.upsert_body_profile(
                BodyProfileUpdate(**FULL, is_default=bool(op["is_default"])), user_id=user_id, db=db
            )
    except BodyProfileNotFoundError:
        pass


_OP = st.fixed_dictionaries(
    {
        "kind": st.sampled_from(["create", "update", "delete", "upsert"]),
        "target": st.integers(0, 5),
        "is_default": st.sampled_from([True, False, None]),
    }
)


@hypothesis_settings(max_examples=60, deadline=None)
@given(batches=st.lists(st.lists(_OP, min_size=1, max_size=3), min_size=1, max_size=5))
def test_concurrent_profile_writes_keep_exactly_one_default(batches):
    async def scenario():
        user_id = str(uuid.uuid4())
        db = _new_db(user_id)
        for batch in batches:
            await asyncio.gather(*(_run(op, user_id, db) for op in batch))
            _assert_invariant(db)

    asyncio.run(scenario())


class _CrashingDB(FakeDB):
    """Fails every write after the first ``writes_left``."""

    writes_left = 10**9

    def table(self, name):
        db = self

        class _Builder(FakeBuilder):
            def execute(self):
                if self._mode is not None:
                    if db.writes_left <= 0:
                        raise RuntimeError("process died")
                    db.writes_left -= 1
                return super().execute()

        return _Builder(self, name)


@pytest.mark.asyncio
@pytest.mark.parametrize("crash_after", [0, 1, 2, 3])
@pytest.mark.parametrize("kind", ["create", "update", "delete", "upsert"])
async def test_a_crash_between_writes_never_leaves_zero_defaults(kind, crash_after):
    user_id = str(uuid.uuid4())
    seed = _new_db(user_id)
    for _ in range(2):
        await _run({"kind": "create", "target": 0, "is_default": True}, user_id, seed)
    current = _defaults(seed)[0]
    index = [p["id"] for p in seed.rows["body_profiles"]].index(current)
    db = _CrashingDB(rows=seed.rows)
    db.writes_left = crash_after

    try:
        await _run(
            {"kind": kind, "target": index if kind == "delete" else 1 - index, "is_default": True},
            user_id,
            db,
        )
    except DatabaseError:
        pass

    assert _defaults(db)


@pytest.mark.asyncio
@pytest.mark.parametrize("crash_after", [0, 1, 2])
async def test_a_failed_delete_of_the_last_profile_keeps_its_link(crash_after):
    """The last profile stays the default until it is really gone."""
    user_id = str(uuid.uuid4())
    seed = _new_db(user_id)
    await _run({"kind": "create", "target": 0, "is_default": True}, user_id, seed)
    profile_id = _defaults(seed)[0]
    db = _CrashingDB(rows=seed.rows)
    db.writes_left = crash_after

    try:
        await _run({"kind": "delete", "target": 0, "is_default": None}, user_id, db)
    except DatabaseError:
        pass

    link = db.rows["users"][0]["body_profile_id"]
    assert len(db.rows["body_profiles"]) == (1 if crash_after == 0 else 0)
    # A crash between the two writes leaves a link to nothing, which reads ignore.
    assert link == (None if crash_after == 2 else profile_id)
    db.writes_left = 0
    listed = await user_service.list_body_profile_rows(db, user_id=user_id)
    assert [row["id"] for row in listed] == [row["id"] for row in db.rows["body_profiles"]]


LOST_FLAGS = [(False, False, False), (None, None, None), (None, False, None)]


def _lost(flags, linked):
    """Three profiles, "p2" the newest, as an older version could leave them."""
    db = _new_db(USER)
    db.rows["users"][0]["body_profile_id"] = linked
    db.rows["body_profiles"] = [
        body_profile_row(id=PROFILES[i], user_id=USER, name=f"p{i}", is_default=flag, created_at=f"2026-01-0{i + 1}T00:00:00")
        for i, flag in enumerate(flags)
    ]
    return db


@pytest.mark.asyncio
@pytest.mark.parametrize("flags", LOST_FLAGS)
@pytest.mark.parametrize("linked, default", [(PROFILES[0], "p0"), (PROFILES[1], "p1"), ("gone", "p2"), (None, "p2")])
async def test_a_user_who_lost_the_default_flag_still_has_one_default(flags, linked, default):
    db = _lost(flags, linked)

    listed = (await users_module.list_body_profiles(user_id=USER, db=db))["data"]["body_profiles"]
    single = (await users_module.get_body_profile(user_id=USER, db=db))["data"]

    assert [(p["name"], p["is_default"]) for p in listed][0] == (default, True)
    assert [p["is_default"] for p in listed] == [True, False, False]
    assert (single["name"], single["is_default"]) == (default, True)


@pytest.mark.asyncio
@pytest.mark.parametrize("flags", LOST_FLAGS)
async def test_an_edit_brings_a_lost_default_flag_back(flags):
    """The edit form of installed apps sends ``is_default: null``."""
    db = _lost(flags, PROFILES[1])
    change = BodyProfileUpdate(name="new", is_default=None)

    other = await users_module.update_body_profile(uuid.UUID(PROFILES[0]), change, user_id=USER, db=db)
    assert other["data"]["is_default"] is False
    default = await users_module.update_body_profile(uuid.UUID(PROFILES[1]), change, user_id=USER, db=db)
    assert default["data"]["is_default"] is True

    assert _defaults(db) == [PROFILES[1]]


@pytest.mark.asyncio
async def test_a_save_of_the_default_brings_a_lost_link_back():
    db = _lost((None, None, None), None)

    await users_module.update_body_profile(uuid.UUID(PROFILES[2]), BodyProfileUpdate(name="new"), user_id=USER, db=db)

    _assert_invariant(db)
    assert _defaults(db) == [PROFILES[2]]


@pytest.mark.asyncio
async def test_no_read_asks_for_the_encrypted_column():
    db = _lost((True, False, False), PROFILES[0])

    await user_service.fetch_default_body_profile(db, user_id=USER)

    columns = [columns for table, columns in db.selects if table == "body_profiles"]
    assert columns and all("*" not in c and "encrypted_data" not in c for c in columns)


@pytest.mark.asyncio
async def test_a_save_without_an_id_changes_the_default_of_a_user_who_lost_the_flag():
    db = _lost((None, False, None), PROFILES[1])

    await users_module.upsert_body_profile(BodyProfileUpdate(name="new"), user_id=USER, db=db)

    assert [p["name"] for p in db.rows["body_profiles"]] == ["p0", "new", "p2"]


@pytest.mark.asyncio
async def test_deleting_the_default_of_a_user_who_lost_the_flag_hands_it_on():
    db = _lost((False, False, False), PROFILES[1])

    await users_module.delete_body_profile(uuid.UUID(PROFILES[1]), user_id=USER, db=db)

    _assert_invariant(db)
    assert _defaults(db) == [PROFILES[2]]


@pytest.mark.asyncio
async def test_a_flagged_profile_beats_the_link():
    db = _lost((True, False, None), PROFILES[1])

    listed = (await users_module.list_body_profiles(user_id=USER, db=db))["data"]["body_profiles"]

    assert [(p["name"], p["is_default"]) for p in listed] == [("p0", True), ("p2", False), ("p1", False)]


@pytest.mark.asyncio
async def test_a_refused_switch_keeps_the_default():
    seed = _lost((True, False, False), PROFILES[0])
    db = _CrashingDB(rows=seed.rows)
    db.writes_left = 0

    with pytest.raises(DatabaseError):
        await users_module.update_body_profile(
            uuid.UUID(PROFILES[1]), BodyProfileUpdate(is_default=True), user_id=USER, db=db
        )

    _assert_invariant(db)
    assert _defaults(db) == [PROFILES[0]]


@pytest.mark.asyncio
async def test_a_false_flag_neither_moves_nor_clears_the_default():
    db = _lost((True, False, False), PROFILES[0])

    for profile in PROFILES[:2]:
        await users_module.update_body_profile(
            uuid.UUID(profile), BodyProfileUpdate(is_default=False), user_id=USER, db=db
        )

    _assert_invariant(db)
    assert _defaults(db) == [PROFILES[0]]


@pytest.mark.asyncio
@pytest.mark.parametrize("flags", LOST_FLAGS)
@pytest.mark.parametrize("linked, default", [(PROFILES[0], PROFILES[0]), (None, PROFILES[2])])
async def test_a_new_profile_does_not_take_a_lost_default(flags, linked, default):
    db = _lost(flags, linked)

    created = await users_module.create_body_profile(BodyProfileCreate(**FULL, is_default=False), user_id=USER, db=db)

    assert created["data"]["is_default"] is False
    assert _defaults(db) == [default]
