/**
 * Request coalescing + freshness cache.
 *
 * Why this exists:
 *   - React StrictMode (dev) runs mount effects twice; both invocations must
 *     share ONE network request.
 *   - Multiple components can legitimately request the same read (dashboard
 *     + wardrobe for /items, ReferralBanner + SubscriptionPanel for
 *     /referral/code); they must share one in-flight promise and reuse a
 *     fresh result instead of each hitting the network.
 *   - Route transitions re-mount pages that unconditionally refetch; a
 *     freshness window lets them reuse data that is still current.
 *
 * Design:
 *   - Keyed by a stable string; callers build the key from endpoint +
 *     query + user scope.
 *   - One in-flight promise per key. Concurrent callers receive the same
 *     promise; when it settles, the entry is converted to a cached result
 *     with a `updatedAt` timestamp.
 *   - Fresh reads (within `freshnessMs`) resolve from cache without a
 *     network call. `force` bypasses freshness and re-requests.
 *   - Failures remove the in-flight entry and never poison the cache.
 *   - `invalidateRequest(key)` / `invalidateRequestsByPrefix(prefix)` forget the
 *     cached result AND the pending request, so the next read hits the network
 *     (call after mutations). A forgotten request still resolves for whoever
 *     awaits it, but can no longer touch the cache.
 *   - `clearRequestCache()` forgets everything (call on logout / user switch).
 *
 * IMPORTANT: this caches the promise of the FETCH RESULT, not the state
 * mutations. Store actions that call `request()` must still apply the
 * response to their state when the promise resolves. Coalescing only
 * dedupes the wire request; it never skips store updates.
 */

import { logger } from '@/lib/logger'

const inFlight = new Map<string, Promise<unknown>>()
const cached = new Map<string, { value: unknown; updatedAt: number }>()

const DEFAULT_FRESHNESS_MS = 30_000

export interface RequestOptions {
  /** Re-request even when a fresh cached result exists. */
  force?: boolean
  /** Treat data younger than this as fresh (ms). Default 30s. */
  freshnessMs?: number
  /** Extra context for dev logging (e.g. which component requested). */
  label?: string
}

/**
 * Coalesce + cache a data fetch.
 *
 * @param key stable request identity (endpoint + query + user scope)
 * @param fetcher network call (runs at most once per key while in flight)
 * @param options force / freshness / label
 */
export async function request<T>(
  key: string,
  fetcher: () => Promise<T>,
  options: RequestOptions = {}
): Promise<T> {
  const { force = false, freshnessMs = DEFAULT_FRESHNESS_MS, label } = options

  // Fresh cache hit — no network.
  if (!force) {
    const hit = cached.get(key)
    if (hit && Date.now() - hit.updatedAt < freshnessMs) {
      if (import.meta.env.DEV) {
        logger.info(`[request-cache] fresh hit ${key}${label ? ` (${label})` : ''}`)
      }
      return hit.value as T
    }
  }

  // In-flight coalescing — share the pending promise.
  const pending = inFlight.get(key)
  if (pending) {
    if (import.meta.env.DEV) {
      logger.info(`[request-cache] coalesced ${key}${label ? ` (${label})` : ''}`)
    }
    return pending as Promise<T>
  }

  if (import.meta.env.DEV) {
    logger.info(`[request-cache] network ${key}${force ? ' (force)' : ''}${label ? ` (${label})` : ''}`)
  }

  const promise = fetcher().then(
    (value) => {
      // Only the request that still owns the key may cache: one that was
      // invalidated while pending carries pre-mutation data.
      if (inFlight.get(key) === promise) {
        inFlight.delete(key)
        cached.set(key, { value, updatedAt: Date.now() })
      }
      return value
    },
    (error: unknown) => {
      // Never cache failures; allow the next caller to retry.
      if (inFlight.get(key) === promise) inFlight.delete(key)
      throw error
    }
  )

  inFlight.set(key, promise)
  return promise
}

/** Forget a key so the next read re-fetches (call after mutations). */
export function invalidateRequest(key: string): void {
  if (import.meta.env.DEV) {
    logger.info(`[request-cache] invalidate ${key}`)
  }
  cached.delete(key)
  inFlight.delete(key)
}

/** Forget every key that starts with `prefix`, e.g. all pages and filters of a list. */
export function invalidateRequestsByPrefix(prefix: string): void {
  for (const key of new Set([...cached.keys(), ...inFlight.keys()])) {
    if (key.startsWith(prefix)) invalidateRequest(key)
  }
}

/**
 * One per list. Call `saved` after every mutation; `read` repeats a read that a
 * save overtook, because its answer still holds the rows from before the save.
 */
export function trackSaves() {
  let saves = 0
  return {
    saved: () => {
      saves += 1
    },
    read: async <T>(fetcher: () => Promise<T>): Promise<T> => {
      for (;;) {
        const before = saves
        const result = await fetcher()
        if (before === saves) return result
      }
    },
  }
}

/** Reset the entire cache. Call on logout / auth user change. */
export function clearRequestCache(): void {
  inFlight.clear()
  cached.clear()
  if (import.meta.env.DEV) {
    logger.info('[request-cache] cleared')
  }
}

/** Test helpers. */
export const __requestCacheInternals = {
  inFlightCount: () => inFlight.size,
  cachedCount: () => cached.size,
}
