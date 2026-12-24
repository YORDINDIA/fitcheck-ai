/**
 * lib/auth is the only owner of the token pair: nothing the auth store
 * persists, rehydrates or refreshes may bring back a pair that was rotated out.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import axios from 'axios'
import MockAdapter from 'axios-mock-adapter'
import * as fc from 'fast-check'

vi.mock('@/components/ui/use-toast', () => ({ toast: vi.fn() }))

import { apiClient, refreshTokens } from '@/api/client'
import { getTokens, resetForcedLogoutFlag, setTokens } from '@/lib/auth'
import { clearRequestCache } from '@/lib/requestCache'
import { useAuthStore } from '@/stores/authStore'
import { useClosetStore } from '@/stores/wardrobeStore'
import type { User } from '@/types'

const PERSIST_KEY = 'fitcheck-auth-storage'
const user = { id: 'user-1', email: 'person@example.com', full_name: 'Old Name' } as User
const freshUser = { ...user, full_name: 'Fresh Name' } as User

let issued = 0
/** A new, unexpired token pair (the refresh-rejection latch remembers old strings). */
function pair(expiresInSeconds = 3600) {
  issued += 1
  const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + expiresInSeconds, n: issued }))
  return { access_token: `h.${payload}.s`, refresh_token: `refresh-${issued}` }
}

/** What every deployed build before this one left in localStorage. */
function seedStoredSession(tokens: ReturnType<typeof pair>, persistedTokens = tokens) {
  localStorage.setItem('fitcheck_auth_tokens', JSON.stringify(tokens))
  localStorage.setItem(
    PERSIST_KEY,
    JSON.stringify({ state: { user, tokens: persistedTokens, isAuthenticated: true }, version: 0 }),
  )
}

const reload = async () => {
  clearRequestCache()
  await useAuthStore.persist.rehydrate()
}

describe('auth token ownership', () => {
  let api: MockAdapter
  let refreshPost: ReturnType<typeof vi.fn>

  beforeEach(async () => {
    localStorage.clear()
    clearRequestCache()
    resetForcedLogoutFlag()
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    api = new MockAdapter(apiClient)
    api.onGet('/api/v1/users/me').reply(200, { data: freshUser })
    api.onPost('/api/v1/auth/logout').reply(200, {})
    refreshPost = vi.spyOn(axios, 'post') as unknown as ReturnType<typeof vi.fn>
  })

  afterEach(() => {
    api.restore()
    vi.restoreAllMocks()
  })

  it('keeps a rotated pair when the store persists and the page reloads', async () => {
    const first = pair()
    const second = pair()
    seedStoredSession(first)
    await reload()

    // A request hits a 401, and the client rotates the pair.
    api.onGet('/x').replyOnce(401)
    api.onGet('/x').reply(200, {})
    refreshPost.mockResolvedValueOnce({ data: { data: second } })
    await apiClient.get('/x')
    expect(getTokens()).toEqual(second)

    useAuthStore.getState().clearError() // any later persist
    await reload()

    expect(getTokens()).toEqual(second)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
  })

  it('keeps a user signed in whose tokens exist only in the old persisted copy', async () => {
    const tokens = pair()
    seedStoredSession(tokens)
    localStorage.removeItem('fitcheck_auth_tokens')
    await reload()
    expect(getTokens()).toEqual(tokens)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
  })

  it('restores the session on a real page load and drops token-named keys', async () => {
    const tokens = pair()
    seedStoredSession(tokens)
    localStorage.setItem(`fitcheck_calendar_connected_${tokens.access_token}`, '1')
    vi.resetModules()
    const { useAuthStore: loaded } = await import('@/stores/authStore')
    expect(loaded.getState()).toMatchObject({ isAuthenticated: true, hasHydrated: true, user: { id: user.id } })
    expect(Object.keys(localStorage).filter((key) => key.includes(tokens.access_token))).toEqual([])
    expect(getTokens()).toEqual(tokens)
  })

  it('prefers the live pair over a stale persisted copy', async () => {
    const stale = pair()
    const live = pair()
    seedStoredSession(live, stale)
    await reload()
    expect(getTokens()).toEqual(live)
    useAuthStore.getState().clearError()
    expect(localStorage.getItem(PERSIST_KEY)).not.toContain('refresh_token')
  })

  it('is signed out after a reload when no tokens are left', async () => {
    seedStoredSession(pair())
    localStorage.removeItem('fitcheck_auth_tokens')
    localStorage.setItem(PERSIST_KEY, JSON.stringify({ state: { user, isAuthenticated: true }, version: 0 }))
    await reload()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
  })

  it('applies the refreshed user even when that request itself rotated the tokens', async () => {
    seedStoredSession(pair(-3600))
    const next = pair()
    refreshPost.mockResolvedValueOnce({ data: { data: next } })
    await reload()
    await vi.waitFor(() => expect(useAuthStore.getState().user?.full_name).toBe('Fresh Name'))
    expect(refreshPost).toHaveBeenCalledTimes(1)
    expect(getTokens()).toEqual(next)
  })

  it('uses the pair another tab stored when its own refresh is rejected as already used', async () => {
    setTokens(pair())
    const otherTab = pair()
    api.onGet('/x').replyOnce(401)
    api.onGet('/x').reply(200, { ok: true })
    refreshPost.mockImplementationOnce(async () => {
      localStorage.setItem('fitcheck_auth_tokens', JSON.stringify(otherTab))
      throw Object.assign(new Error('already used'), { response: { status: 401 } })
    })

    await expect(apiClient.get('/x')).resolves.toMatchObject({ data: { ok: true } })
    expect(getTokens()).toEqual(otherTab)
  })

  it('takes turns across tabs and skips the refresh another tab finished meanwhile', async () => {
    setTokens(pair())
    const otherTab = pair()
    const request = vi.fn(async (_name: string, _options: unknown, run: () => Promise<void>) => {
      setTokens(otherTab) // the other tab held the lock and rotated first
      return run()
    })
    vi.stubGlobal('navigator', { ...navigator, locks: { request } })
    api.onGet('/x').replyOnce(401)
    api.onGet('/x').reply(200, { ok: true })

    await apiClient.get('/x').finally(() => vi.unstubAllGlobals())
    expect(request).toHaveBeenCalledTimes(1)
    expect(refreshPost).not.toHaveBeenCalled()
    expect(getTokens()).toEqual(otherTab)
  })

  it('keeps a pair stored while its own refresh was in flight', async () => {
    setTokens(pair())
    const other = pair()
    let finish!: (value: unknown) => void
    refreshPost.mockReturnValueOnce(new Promise((resolve) => (finish = resolve)))
    const refreshing = refreshTokens()
    await vi.waitFor(() => expect(refreshPost).toHaveBeenCalled())
    setTokens(other)
    finish({ data: { data: pair() } })
    await refreshing
    expect(getTokens()).toEqual(other)
  })

  it('refreshes without the lock when a suspended tab never releases it', async () => {
    vi.useFakeTimers()
    setTokens(pair())
    const next = pair()
    refreshPost.mockResolvedValueOnce({ data: { data: next } })
    const request = (_name: string, { signal }: { signal: AbortSignal }) =>
      new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason)))
    vi.stubGlobal('navigator', { ...navigator, locks: { request } })
    try {
      const refreshing = refreshTokens()
      await vi.advanceTimersByTimeAsync(20_000)
      await refreshing
    } finally {
      vi.unstubAllGlobals()
      vi.useRealTimers()
    }
    expect(refreshPost).toHaveBeenCalledTimes(1)
    expect(getTokens()).toEqual(next)
  })

  describe.each([
    ['a network error', new Error('Network Error')],
    ['a timeout', Object.assign(new Error('timeout'), { code: 'ECONNABORTED' })],
    ['a 503', Object.assign(new Error('503'), { response: { status: 503 } })],
    ['a 429', Object.assign(new Error('429'), { response: { status: 429 } })],
  ])('when the refresh hits %s', (_name, failure) => {
    it('fails the request but keeps the session, and a later request recovers', async () => {
      const tokens = pair()
      seedStoredSession(tokens)
      await reload()
      api.onGet('/x').replyOnce(401)
      refreshPost.mockRejectedValueOnce(failure)
      await expect(apiClient.get('/x')).rejects.toBe(failure)
      expect(getTokens()).toEqual(tokens)

      const next = pair()
      api.onGet('/x').replyOnce(401)
      api.onGet('/x').reply(200, {})
      refreshPost.mockResolvedValueOnce({ data: { data: next } })
      // The failure is shared for a few seconds.
      const now = Date.now()
      vi.spyOn(Date, 'now').mockReturnValue(now + 6_000)
      await apiClient.get('/x')
      expect(getTokens()).toEqual(next)
    })

    it('store.refreshToken rethrows and stays signed in', async () => {
      const tokens = pair()
      seedStoredSession(tokens)
      await reload()
      refreshPost.mockRejectedValueOnce(failure)
      await expect(useAuthStore.getState().refreshToken()).rejects.toBe(failure)
      expect(getTokens()).toEqual(tokens)
      expect(useAuthStore.getState()).toMatchObject({ isAuthenticated: true, user: { id: user.id } })
    })
  })

  it.each([400, 401])('signs out when the server rejects the refresh token with %s', async (status) => {
    const rejection = Object.assign(new Error('rejected'), { response: { status } })
    seedStoredSession(pair())
    await reload()
    refreshPost.mockRejectedValueOnce(rejection)
    await expect(useAuthStore.getState().refreshToken()).rejects.toThrow()
    expect(getTokens()).toBeNull()
    expect(useAuthStore.getState()).toMatchObject({ isAuthenticated: false, user: null })

    setTokens(pair())
    api.onGet('/x').reply(401)
    refreshPost.mockRejectedValueOnce(rejection)
    await expect(apiClient.get('/x')).rejects.toThrow()
    expect(getTokens()).toBeNull()
  })

  it('does not bring a session back when the user signs out during a refresh', async () => {
    seedStoredSession(pair())
    await reload()
    let finish!: (value: unknown) => void
    refreshPost.mockReturnValueOnce(new Promise((resolve) => (finish = resolve)))
    api.onGet('/x').replyOnce(401)
    api.onGet('/x').reply(200, {})
    const pending = apiClient.get('/x').catch(() => {})
    await vi.waitFor(() => expect(refreshPost).toHaveBeenCalled())

    await useAuthStore.getState().logout()
    finish({ data: { data: pair() } })
    await pending

    expect(getTokens()).toBeNull()
  })

  it('scopes the request cache by person, not by token', async () => {
    const tokenOf = (sub: string) => {
      const token = pair()
      return { ...token, access_token: `h.${btoa(JSON.stringify({ sub, n: issued }))}.s` }
    }
    api.onGet(/items/).reply(200, { data: { items: [], total: 0 } })
    const reads = () => api.history.get.filter((r) => r.url?.includes('/items')).length
    const log = vi.spyOn(console, 'info').mockImplementation(() => {})
    useClosetStore.getState().reset()

    setTokens(tokenOf('user-1'))
    await useClosetStore.getState().fetchItems()
    const rotated = tokenOf('user-1')
    setTokens(rotated)
    await useClosetStore.getState().fetchItems()
    expect(reads()).toBe(1)

    setTokens(tokenOf('user-2'))
    await useClosetStore.getState().fetchItems()
    expect(reads()).toBe(2)
    expect(JSON.stringify(log.mock.calls)).not.toContain(rotated.access_token)
  })

  it('property: any order of rotate, persist, refresh, reload and logout keeps the newest pair', async () => {
    const step = fc.constantFrom('rotate', 'persist', 'refreshUser', 'reload', 'logout', 'login')
    await fc.assert(
      fc.asyncProperty(fc.array(step, { maxLength: 12 }), async (steps) => {
        localStorage.clear()
        let newest: ReturnType<typeof pair> | null = pair()
        seedStoredSession(newest)
        await reload()
        for (const name of steps) {
          if (name === 'rotate' && newest) {
            newest = pair()
            setTokens(newest)
          } else if (name === 'persist') {
            useAuthStore.getState().clearError()
          } else if (name === 'refreshUser') {
            await useAuthStore.getState().refreshUser()
          } else if (name === 'reload') {
            await reload()
          } else if (name === 'logout') {
            newest = null
            await useAuthStore.getState().logout()
          } else if (name === 'login') {
            newest = pair()
            api.onPost('/api/v1/auth/login').reply(200, { data: { user, ...newest } })
            await useAuthStore.getState().login('a', 'b')
          }
          expect(getTokens()).toEqual(newest)
          expect(useAuthStore.getState().isAuthenticated).toBe(newest !== null)
        }
      }),
      { numRuns: 60 },
    )
  })
})
