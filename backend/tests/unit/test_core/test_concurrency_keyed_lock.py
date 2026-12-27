"""Unit tests for app.core.concurrency.KeyedLock (A1-17).

The per-user lock serializes read-modify-write sections that a database
unique constraint cannot express — e.g. "first body profile becomes the
default" — so concurrent coroutines for the SAME key must not interleave,
while DIFFERENT keys must not block each other, and the registry holds only
the keys in use. The interleaving property is in tests/properties/test_keyed_lock.py.
"""

import asyncio

import pytest

from app.core.concurrency import PER_USER_LOCK, KeyedLock


@pytest.mark.asyncio
async def test_keyed_lock_serializes_same_key():
    lock = KeyedLock()
    order = []
    in_critical = 0
    max_concurrent = 0

    async def worker(name):
        nonlocal in_critical, max_concurrent
        async with lock(f"user-{name}"):
            in_critical += 1
            max_concurrent = max(max_concurrent, in_critical)
            order.append(name)
            await asyncio.sleep(0.01)
            in_critical -= 1

    # Same key ("user-1" for all) must serialize: at most one inside.
    await asyncio.gather(*(worker("1") for _ in range(5)))
    assert max_concurrent == 1
    assert order == ["1"] * 5


@pytest.mark.asyncio
async def test_keyed_lock_different_keys_do_not_block_each_other():
    lock = KeyedLock()
    in_critical = 0
    max_concurrent = 0

    async def worker(key):
        nonlocal in_critical, max_concurrent
        async with lock(key):
            in_critical += 1
            max_concurrent = max(max_concurrent, in_critical)
            await asyncio.sleep(0.01)
            in_critical -= 1

    await asyncio.gather(*(worker(f"user-{i}") for i in range(5)))
    assert max_concurrent == 5


@pytest.mark.asyncio
async def test_keyed_lock_forgets_a_key_nobody_uses():
    lock = KeyedLock()
    async with lock("a"):
        async with lock("b"):
            assert set(lock._entries) == {"a", "b"}
        assert set(lock._entries) == {"a"}
    assert lock._entries == {}


@pytest.mark.asyncio
async def test_keyed_lock_lets_a_task_take_its_own_key_again():
    lock = KeyedLock()

    async def nested():
        async with lock("a"):
            async with lock("a"):
                pass
            assert set(lock._entries) == {"a"}, "the inner exit gave the key away"

    await asyncio.wait_for(nested(), timeout=5)


@pytest.mark.asyncio
async def test_keyed_lock_survives_a_cancelled_waiter():
    lock = KeyedLock()

    async def wait_for_key():
        async with lock("a"):
            pytest.fail("the key was never free")

    async with lock("a"):
        waiter = asyncio.create_task(wait_for_key())
        await asyncio.sleep(0)
        waiter.cancel()
        await asyncio.gather(waiter, return_exceptions=True)
        assert set(lock._entries) == {"a"}
    assert lock._entries == {}


@pytest.mark.asyncio
async def test_keyed_lock_child_task_waits_for_parent():
    # Reentrancy bookkeeping is per task id (not a ContextVar): a child task
    # spawned inside a held section must still acquire the lock for real —
    # it waits for the parent to release rather than skipping the section.
    lock = KeyedLock()
    order = []

    async def child():
        order.append("child-start")
        async with lock("k"):
            order.append("child-held")

    async def parent():
        async with lock("k"):
            order.append("parent-hold")
            task = asyncio.create_task(child())
            await asyncio.sleep(0.02)
            order.append("parent-release")
            # Release happens on exit; only then may the child enter.
        await task

    await parent()
    assert order == ["parent-hold", "child-start", "parent-release", "child-held"]


@pytest.mark.asyncio
async def test_per_user_lock_singleton_is_usable():
    async with PER_USER_LOCK("user-abc"):
        pass
