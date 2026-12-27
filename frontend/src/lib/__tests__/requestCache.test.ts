/**
 * Tests for the shared request coalescing + freshness cache (lib/requestCache).
 */

import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest'
import * as fc from 'fast-check'
import {
  request,
  invalidateRequest,
  invalidateRequestsByPrefix,
  clearRequestCache,
  __requestCacheInternals,
} from '../requestCache'

describe('requestCache', () => {
  beforeEach(() => {
    clearRequestCache()
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
    clearRequestCache()
  })

  it('runs the network once for concurrent callers of the same key', async () => {
    let resolveFetch: (v: string) => void = () => {}
    const fetchSpy = vi.fn(
      () =>
        new Promise<string>((resolve) => {
          resolveFetch = resolve
        })
    )

    const p1 = request('key-1', fetchSpy)
    const p2 = request('key-1', fetchSpy)

    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(__requestCacheInternals.inFlightCount()).toBe(1)

    resolveFetch('data')
    await expect(p1).resolves.toBe('data')
    await expect(p2).resolves.toBe('data')

    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(__requestCacheInternals.inFlightCount()).toBe(0)
  })

  it('serves a fresh cached result without hitting the network again', async () => {
    const fetchSpy = vi.fn(async () => 'v1')
    await request('key-2', fetchSpy)
    await request('key-2', fetchSpy)

    expect(fetchSpy).toHaveBeenCalledTimes(1)
  })

  it('re-fetches when force is set', async () => {
    const fetchSpy = vi.fn(async () => 'v1')
    await request('key-3', fetchSpy)
    await request('key-3', fetchSpy, { force: true })

    expect(fetchSpy).toHaveBeenCalledTimes(2)
  })

  it('re-fetches after the freshness window expires', async () => {
    const fetchSpy = vi.fn(async () => 'v1')
    await request('key-4', fetchSpy, { freshnessMs: 10_000 })

    vi.advanceTimersByTime(10_001)
    await request('key-4', fetchSpy, { freshnessMs: 10_000 })

    expect(fetchSpy).toHaveBeenCalledTimes(2)
  })

  it('does not cache failures and allows a retry', async () => {
    const fetchSpy = vi
      .fn()
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValueOnce('ok')

    await expect(request('key-5', fetchSpy)).rejects.toThrow('boom')
    await expect(request('key-5', fetchSpy)).resolves.toBe('ok')

    expect(fetchSpy).toHaveBeenCalledTimes(2)
  })

  it('invalidate drops the cached value so the next read re-fetches', async () => {
    const fetchSpy = vi.fn(async () => 'v1')
    await request('key-6', fetchSpy)
    invalidateRequest('key-6')
    await request('key-6', fetchSpy)

    expect(fetchSpy).toHaveBeenCalledTimes(2)
  })

  it('clearAll resets both in-flight and cached entries (logout / user switch)', async () => {
    const fetchSpy = vi.fn(async () => 'v1')
    await request('key-7', fetchSpy)
    clearRequestCache()
    await request('key-7', fetchSpy)

    expect(fetchSpy).toHaveBeenCalledTimes(2)
    expect(__requestCacheInternals.inFlightCount()).toBe(0)
    expect(__requestCacheInternals.cachedCount()).toBe(1)
  })

  it('invalidate drops a pending in-flight entry', () => {
    let resolveFetch: (v: string) => void = () => {}
    const fetchSpy = vi.fn(
      () =>
        new Promise<string>((resolve) => {
          resolveFetch = resolve
        })
    )

    const p = request('key-8', fetchSpy)
    invalidateRequest('key-8')
    expect(__requestCacheInternals.inFlightCount()).toBe(0)

    resolveFetch('data')
    return expect(p).resolves.toBe('data')
  })

  it('scopes keys: different keys do not share promises', async () => {
    const fetchSpy = vi.fn(async (v: string) => v)
    const p1 = request('a', () => fetchSpy('a'))
    const p2 = request('b', () => fetchSpy('b'))

    await expect(p1).resolves.toBe('a')
    await expect(p2).resolves.toBe('b')
    expect(fetchSpy).toHaveBeenCalledTimes(2)
  })

  it('does not cache an in-flight result that was invalidated mid-flight', async () => {
    // Simulates: fetchItems() starts → deleteItem() invalidates → fetchItems()
    // resolves with pre-delete data. The stale response must NOT be cached.
    let resolveFetch: (v: string) => void = () => {}
    const fetchSpy = vi.fn(
      () =>
        new Promise<string>((resolve) => {
          resolveFetch = resolve
        })
    )

    const p1 = request('race-key', fetchSpy)

    // While the request is in flight, a mutation invalidates the key.
    invalidateRequest('race-key')

    // The in-flight request completes with pre-mutation data.
    resolveFetch('stale-data')
    await p1

    // The stale response was delivered to p1 but NOT cached, so the next
    // read re-fetches from the network.
    const fetchSpy2 = vi.fn(async () => 'fresh-data')
    const result = await request('race-key', fetchSpy2)
    expect(result).toBe('fresh-data')
    expect(fetchSpy2).toHaveBeenCalledTimes(1)
  })

  it('caches the first fresh response after an invalidate', async () => {
    const fetchSpy = vi.fn(async () => 'v1')
    await request('key-9', fetchSpy)
    invalidateRequest('key-9')
    await request('key-9', fetchSpy)
    await request('key-9', fetchSpy)

    expect(fetchSpy).toHaveBeenCalledTimes(2)
  })

  it('a read after an invalidate does not join the pending pre-mutation request', async () => {
    let resolveOld: (v: string) => void = () => {}
    const old = request('key-10', () => new Promise<string>((resolve) => (resolveOld = resolve)))
    invalidateRequest('key-10')

    const fresh = request('key-10', async () => 'after')
    resolveOld('before')

    await expect(old).resolves.toBe('before')
    await expect(fresh).resolves.toBe('after')
    await expect(request('key-10', async () => 'refetched')).resolves.toBe('after')
  })

  it('a request forgotten by clearRequestCache cannot write back', async () => {
    let resolveOld: (v: string) => void = () => {}
    const old = request('key-11', () => new Promise<string>((resolve) => (resolveOld = resolve)))
    clearRequestCache()
    resolveOld('previous account')
    await old

    await expect(request('key-11', async () => 'current')).resolves.toBe('current')
  })

  it('model: every read gets data from after the last invalidate, with the fewest requests', async () => {
    const FRESH_MS = 30_000
    const keys = ['list|1', 'list|2', 'detail']
    const key = fc.constantFrom(...keys)
    const step = fc.oneof(
      { weight: 4, arbitrary: fc.record({ op: fc.constant('read' as const), key, force: fc.boolean() }) },
      { weight: 4, arbitrary: fc.record({ op: fc.constant('settle' as const), pick: fc.nat(), ok: fc.boolean() }) },
      fc.record({ op: fc.constant('invalidate' as const), key }),
      fc.record({ op: fc.constant('invalidateLists' as const) }),
      fc.record({ op: fc.constant('clear' as const) }),
      fc.record({ op: fc.constant('wait' as const), ms: fc.integer({ min: 1, max: FRESH_MS }) }),
    )
    /** `version` counts the invalidations of a key; a request belongs to the version it started in. */
    interface Fetch {
      key: string
      version: number
      settledAt: number | null
      settle: (ok: boolean) => void
      state: 'pending' | 'ok' | 'failed'
    }

    await fc.assert(
      fc.asyncProperty(fc.array(step, { maxLength: 30 }), async (steps) => {
        clearRequestCache()
        const version = new Map(keys.map((k) => [k, 0]))
        const bump = (k: string) => version.set(k, version.get(k)! + 1)
        const fetches: Fetch[] = []
        const reads: Promise<void>[] = []

        for (const s of steps) {
          if (s.op === 'read') {
            const mine = fetches.filter((f) => f.key === s.key && f.version === version.get(s.key))
            const cachedFetch = mine
              .filter((f) => f.state === 'ok')
              .sort((a, b) => b.settledAt! - a.settledAt! || fetches.indexOf(b) - fetches.indexOf(a))[0]
            const fresh = cachedFetch && Date.now() - cachedFetch.settledAt! < FRESH_MS
            const reusable =
              fresh && !s.force ? cachedFetch : mine.find((f) => f.state === 'pending')
            const before = fetches.length
            const result = request(
              s.key,
              () =>
                new Promise<number>((resolve, reject) => {
                  const id = fetches.length
                  fetches.push({
                    key: s.key,
                    version: version.get(s.key)!,
                    settledAt: null,
                    state: 'pending',
                    settle: (ok) => (ok ? resolve(id) : reject(new Error('failed'))),
                  })
                }),
              { force: s.force, freshnessMs: FRESH_MS },
            )
            expect(fetches.length - before).toBe(reusable ? 0 : 1)
            const expected = reusable ? fetches.indexOf(reusable) : before
            reads.push(
              result.then(
                (id) => expect(id).toBe(expected),
                () => expect(fetches[expected].state).toBe('failed'),
              ),
            )
          } else if (s.op === 'settle') {
            const pending = fetches.filter((f) => f.state === 'pending')
            if (pending.length === 0) continue
            const target = pending[s.pick % pending.length]
            target.state = s.ok ? 'ok' : 'failed'
            target.settledAt = Date.now()
            target.settle(s.ok)
            await vi.advanceTimersByTimeAsync(0)
          } else if (s.op === 'invalidate') {
            invalidateRequest(s.key)
            bump(s.key)
          } else if (s.op === 'invalidateLists') {
            invalidateRequestsByPrefix('list|')
            bump('list|1')
            bump('list|2')
          } else if (s.op === 'clear') {
            clearRequestCache()
            keys.forEach(bump)
          } else {
            vi.advanceTimersByTime(s.ms)
          }
        }
        fetches.filter((f) => f.state === 'pending').forEach((f) => {
          f.state = 'ok'
          f.settle(true)
        })
        await Promise.all(reads)
      }),
      { numRuns: 300 },
    )
  })
})
