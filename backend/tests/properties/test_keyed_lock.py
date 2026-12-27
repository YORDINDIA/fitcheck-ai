"""One key, one task at a time, whatever the interleaving."""

import asyncio

from hypothesis import given, settings as hypothesis_settings, strategies as st

from app.core.concurrency import KeyedLock

# Each task: which key it locks, how long it waits first, how long it holds.
tasks = st.lists(st.tuples(st.sampled_from("abc"), st.integers(0, 4), st.integers(0, 4)), min_size=2, max_size=8)


@hypothesis_settings(max_examples=300)
@given(tasks=tasks)
def test_one_key_admits_one_task_and_no_lock_is_left_behind(tasks):
    lock = KeyedLock()
    inside = {key: 0 for key in "abc"}

    async def work(key, wait, hold):
        for _ in range(wait):
            await asyncio.sleep(0)
        async with lock(key):
            inside[key] += 1
            assert inside[key] == 1, "two tasks are inside the same key"
            for _ in range(hold):
                await asyncio.sleep(0)
            inside[key] -= 1

    async def run():
        async with asyncio.timeout(5):
            await asyncio.gather(*(work(*task) for task in tasks))

    asyncio.run(run())
    assert lock._entries == {}
