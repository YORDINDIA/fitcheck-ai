import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/auth', () => ({
  getTokenUserId: () => 'user-1',
}))

import { request, clearRequestCache } from '@/lib/requestCache'
import { invalidateUsageCache } from '@/stores/subscriptionStore'

describe('invalidateUsageCache (F1-10)', () => {
  beforeEach(() => {
    clearRequestCache()
  })

  it('drops only the current user\'s cached usage read', async () => {
    // Prime the cache exactly like the store's subKey() would.
    const fetcher = vi.fn().mockResolvedValue({ used_today: 1 })
    await request('subscription:usage:user-1', fetcher)
    await request('subscription:subscription:user-1', fetcher)
    await request('subscription:usage:user-2', fetcher)
    await request('referral:code:user-1', fetcher)

    invalidateUsageCache()

    // The quota read for THIS user is gone; everything else survives.
    const refetches = async (key: string) => {
      const network = vi.fn().mockResolvedValue({})
      await request(key, network)
      return network.mock.calls.length > 0
    }
    expect(await refetches('subscription:usage:user-1')).toBe(true)
    expect(await refetches('subscription:subscription:user-1')).toBe(false)
    expect(await refetches('subscription:usage:user-2')).toBe(false)
    expect(await refetches('referral:code:user-1')).toBe(false)
  })
})
