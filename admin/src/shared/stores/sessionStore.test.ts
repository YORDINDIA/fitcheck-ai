import type { SupabaseClient } from '@supabase/supabase-js'
import { waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useSessionStore } from './sessionStore'

import { apiGet, apiPost } from '@/shared/api/client'
import { normalizeError } from '@/shared/api/errors'
import { clearTokens, getTokens, setTokens } from '@/shared/api/tokens'
import type { MeResponse } from '@/shared/api/types'
import { getSupabase } from '@/shared/lib/supabase'
import { server } from '@/test/msw/server'

// The store reaches the SDK only through getSupabase(). Mocking the wrapper
// (instead of the leaf package) also bypasses its clientPromise cache, so
// every test gets the client it configured. The shared setup file defers its
// store import so this mock registers before the store binds the module.
vi.mock('@/shared/lib/supabase', () => ({
  getSupabase: vi.fn(),
}))

const mockedGetSupabase = vi.mocked(getSupabase)

const oauthSession = {
  access_token: 'oauth-access-token',
  refresh_token: 'oauth-refresh-token',
}

function fakeSupabaseClient(
  overrides: {
    signInWithOAuth?: ReturnType<typeof vi.fn>
    getSession?: ReturnType<typeof vi.fn>
  } = {},
): SupabaseClient {
  const auth = {
    signInWithOAuth: vi.fn().mockResolvedValue({ data: {}, error: null }),
    getSession: vi.fn().mockResolvedValue({ data: { session: null }, error: null }),
    ...overrides,
  }
  return { auth } as unknown as SupabaseClient
}

beforeEach(() => {
  clearTokens()
  useSessionStore.setState({
    status: 'loading',
    user: null,
    role: null,
    permissions: [],
    permissionDenied: false,
    error: null,
    idleSince: Date.now(),
    lastLogoutReason: null,
  })
})

describe('sessionStore.bootstrap', () => {
  it('returns anon without tokens and never calls the API', async () => {
    const result = await useSessionStore.getState().bootstrap()
    expect(result).toBe('anon')
    expect(useSessionStore.getState().status).toBe('anon')
  })

  it('bootstraps authed from a valid token', async () => {
    setTokens({ access_token: 't', refresh_token: 'r' })
    const result = await useSessionStore.getState().bootstrap()
    expect(result).toBe('authed')
    const state = useSessionStore.getState()
    expect(state.status).toBe('authed')
    expect(state.role).toBe('super_admin')
    expect(state.permissions).toEqual(['*'])
    expect(state.user?.email).toBe('admin@fitcheckaiapp.com')
  })

  it('returns forbidden on 403, flags permissionDenied, clears tokens', async () => {
    server.use(
      http.get('*/api/v1/admin/me', () =>
        HttpResponse.json(
          { error: 'Forbidden', code: 'PERMISSION_DENIED', details: {} },
          { status: 403 },
        ),
      ),
    )
    setTokens({ access_token: 't', refresh_token: 'r' })
    const result = await useSessionStore.getState().bootstrap()
    expect(result).toBe('forbidden')
    expect(useSessionStore.getState().status).toBe('anon')
    expect(useSessionStore.getState().permissionDenied).toBe(true)
    expect(getTokens()).toBeNull()
  })

  it('returns anon on 401 and clears tokens', async () => {
    server.use(
      http.get('*/api/v1/admin/me', () =>
        HttpResponse.json(
          { error: 'Unauthorized', code: 'AUTH_UNAUTHORIZED', details: {} },
          { status: 401 },
        ),
      ),
    )
    setTokens({ access_token: 't', refresh_token: 'r' })
    const result = await useSessionStore.getState().bootstrap()
    expect(result).toBe('anon')
    expect(useSessionStore.getState().permissionDenied).toBe(false)
    expect(getTokens()).toBeNull()
  })

  it('keeps the tokens for every failure that is not a rejection of the session', async () => {
    const tokens = { access_token: 't', refresh_token: 'r' }
    for (const status of [0, 404, 408, 429, 500, 502, 503, 504]) {
      server.use(
        http.get('*/api/v1/admin/me', () =>
          status === 0
            ? HttpResponse.error()
            : HttpResponse.json({ error: 'Down', code: 'INTERNAL_ERROR' }, { status }),
        ),
      )
      setTokens(tokens)
      expect(await useSessionStore.getState().bootstrap()).toBe('unavailable')
      expect(useSessionStore.getState()).toMatchObject({
        status: 'unavailable',
        permissionDenied: false,
        lastLogoutReason: null,
        error: { status },
      })
      expect(getTokens()).toEqual(tokens)
    }
  })

  it('keeps the tokens when the access token expired and the refresh call is unavailable', async () => {
    server.use(
      http.get('*/api/v1/admin/me', () =>
        HttpResponse.json({ error: 'Unauthorized', code: 'AUTH_UNAUTHORIZED' }, { status: 401 }),
      ),
      http.post('*/api/v1/auth/refresh', () => HttpResponse.error()),
    )
    setTokens({ access_token: 'stale', refresh_token: 'r' })
    expect(await useSessionStore.getState().bootstrap()).toBe('unavailable')
    expect(useSessionStore.getState().error?.code).toBe('NETWORK_ERROR')
    expect(getTokens()?.refresh_token).toBe('r')
  })
})

describe('sessionStore.login', () => {
  it('stores tokens and bootstraps on success', async () => {
    const result = await useSessionStore
      .getState()
      .login('admin@fitcheckaiapp.com', 'correct-horse')
    expect(result).toBe('authed')
    expect(getTokens()?.access_token).toBe('test-access-token')
    expect(useSessionStore.getState().status).toBe('authed')
    expect(useSessionStore.getState().role).toBe('super_admin')
  })

  it('rejects with a typed ApiError on invalid credentials', async () => {
    await expect(
      useSessionStore.getState().login('admin@fitcheckaiapp.com', 'wrong-password'),
    ).rejects.toMatchObject({ code: 'AUTH_INVALID_CREDENTIALS', status: 401 })
    expect(useSessionStore.getState().status).toBe('anon')
    expect(getTokens()).toBeNull()
  })

  it('rejects PERMISSION_DENIED when /me 403s after a successful login', async () => {
    server.use(
      http.get('*/api/v1/admin/me', () =>
        HttpResponse.json(
          { error: 'Forbidden', code: 'PERMISSION_DENIED', details: {} },
          { status: 403 },
        ),
      ),
    )
    await expect(
      useSessionStore.getState().login('admin@fitcheckaiapp.com', 'correct-horse'),
    ).rejects.toMatchObject({ code: 'PERMISSION_DENIED', status: 403 })
    expect(useSessionStore.getState().permissionDenied).toBe(true)
    expect(getTokens()).toBeNull()
  })

  it('rejects when /me 404s after a successful login (surfaces the bootstrap error)', async () => {
    server.use(
      http.get('*/api/v1/admin/me', () =>
        HttpResponse.json(
          { error: 'Not Found', code: 'HTTP_ERROR', details: {}, correlation_id: 'me-404-cid' },
          { status: 404 },
        ),
      ),
    )
    await expect(
      useSessionStore.getState().login('admin@fitcheckaiapp.com', 'correct-horse'),
    ).rejects.toMatchObject({ code: 'HTTP_ERROR', status: 404, correlationId: 'me-404-cid' })
    expect(useSessionStore.getState().status).toBe('anon')
    expect(useSessionStore.getState().permissionDenied).toBe(false)
    expect(getTokens()).toBeNull()
  })

  it('rejects with a client-side INTERNAL_ERROR when the envelope carries no tokens', async () => {
    server.use(
      http.post('*/api/v1/auth/login', () =>
        HttpResponse.json({ data: {}, message: 'OK' }, { status: 200 }),
      ),
    )
    await expect(
      useSessionStore.getState().login('admin@fitcheckaiapp.com', 'correct-horse'),
    ).rejects.toMatchObject({ code: 'INTERNAL_ERROR', status: 0 })
    expect(useSessionStore.getState().status).toBe('anon')
    expect(getTokens()).toBeNull()
  })

  it('rejects with the ACCOUNT_SUSPENDED ApiError when /me 401s after a successful login', async () => {
    server.use(
      http.get('*/api/v1/admin/me', () =>
        HttpResponse.json(
          { error: 'Account is suspended', code: 'ACCOUNT_SUSPENDED', details: {} },
          { status: 401 },
        ),
      ),
    )
    await expect(
      useSessionStore.getState().login('admin@fitcheckaiapp.com', 'correct-horse'),
    ).rejects.toMatchObject({ code: 'ACCOUNT_SUSPENDED', status: 401 })
    expect(useSessionStore.getState().status).toBe('anon')
    expect(useSessionStore.getState().permissionDenied).toBe(false)
    expect(useSessionStore.getState().error?.code).toBe('ACCOUNT_SUSPENDED')
    expect(getTokens()).toBeNull()
  })

  it('rejects with the ApiError when /me 5xxs after a successful login (no silent loop)', async () => {
    server.use(
      http.get('*/api/v1/admin/me', () =>
        HttpResponse.json(
          { error: 'Internal Server Error', code: 'INTERNAL_ERROR', details: {} },
          { status: 500 },
        ),
      ),
    )
    await expect(
      useSessionStore.getState().login('admin@fitcheckaiapp.com', 'correct-horse'),
    ).rejects.toMatchObject({ code: 'INTERNAL_ERROR', status: 500 })
    expect(useSessionStore.getState().status).toBe('anon')
    expect(useSessionStore.getState().permissionDenied).toBe(false)
    expect(useSessionStore.getState().error?.code).toBe('INTERNAL_ERROR')
    expect(getTokens()).toBeNull()
  })

  it('rejects with a client-side NETWORK_ERROR when /me is unreachable after login', async () => {
    server.use(http.get('*/api/v1/admin/me', () => HttpResponse.error()))
    await expect(
      useSessionStore.getState().login('admin@fitcheckaiapp.com', 'correct-horse'),
    ).rejects.toMatchObject({ code: 'NETWORK_ERROR', status: 0 })
    expect(useSessionStore.getState().status).toBe('anon')
    expect(useSessionStore.getState().error?.code).toBe('NETWORK_ERROR')
  })
})

describe('sessionStore unauthorized event', () => {
  it('logs out with reason unauthorized when session:unauthorized fires', () => {
    setTokens({ access_token: 't', refresh_token: 'r' })
    useSessionStore.setState({
      status: 'authed',
      user: null,
      role: 'super_admin',
      permissions: ['*'],
    })
    window.dispatchEvent(new CustomEvent('session:unauthorized'))
    const state = useSessionStore.getState()
    expect(state.status).toBe('anon')
    expect(state.lastLogoutReason).toBe('unauthorized')
    expect(getTokens()).toBeNull()
  })
})

describe('sessionStore silent token refresh', () => {
  it('bootstraps authed after a 401 + successful refresh (retries /me)', async () => {
    let meCalls = 0
    server.use(
      http.get('*/api/v1/admin/me', ({ request }) => {
        meCalls += 1
        const auth = request.headers.get('authorization')
        if (meCalls === 1) {
          expect(auth).toBe('Bearer stale-token')
          return HttpResponse.json(
            { error: 'Unauthorized', code: 'AUTH_UNAUTHORIZED', details: {} },
            { status: 401 },
          )
        }
        expect(auth).toBe('Bearer refreshed-access-token')
        return HttpResponse.json({
          user: {
            id: 'admin_1',
            email: 'admin@fitcheckaiapp.com',
            full_name: 'Ada Admin',
            avatar_url: null,
            is_active: true,
            role: 'super_admin',
            created_at: '2026-01-01T00:00:00Z',
            last_login_at: '2026-08-01T00:00:00Z',
          },
          role: 'super_admin',
          permissions: ['*'],
        })
      }),
    )
    setTokens({ access_token: 'stale-token', refresh_token: 'valid-refresh-token' })

    const result = await useSessionStore.getState().bootstrap()

    expect(result).toBe('authed')
    expect(useSessionStore.getState().status).toBe('authed')
    expect(useSessionStore.getState().role).toBe('super_admin')
    expect(meCalls).toBe(2)
    expect(getTokens()?.access_token).toBe('refreshed-access-token')
  })

  it('logs out with reason unauthorized + session-expired error when refresh fails', async () => {
    server.use(
      http.get('*/api/v1/admin/me', () =>
        HttpResponse.json(
          { error: 'Unauthorized', code: 'AUTH_UNAUTHORIZED', details: {} },
          { status: 401 },
        ),
      ),
      http.post('*/api/v1/auth/refresh', () =>
        HttpResponse.json(
          { error: 'Invalid or expired refresh token', code: 'AUTH_TOKEN_EXPIRED', details: {} },
          { status: 401 },
        ),
      ),
    )
    setTokens({ access_token: 'stale-token', refresh_token: 'dead-refresh-token' })

    const result = await useSessionStore.getState().bootstrap()

    expect(result).toBe('anon')
    expect(useSessionStore.getState().status).toBe('anon')
    expect(useSessionStore.getState().lastLogoutReason).toBe('unauthorized')
    expect(useSessionStore.getState().error?.code).toBe('AUTH_UNAUTHORIZED')
    expect(getTokens()).toBeNull()
  })

  it('keeps an in-session user authed across a mid-flight refresh', async () => {
    let meCalls = 0
    server.use(
      http.get('*/api/v1/admin/me', ({ request }) => {
        meCalls += 1
        if (request.headers.get('authorization') === 'Bearer refreshed-access-token') {
          return HttpResponse.json({
            user: {
              id: 'admin_1',
              email: 'admin@fitcheckaiapp.com',
              full_name: 'Ada Admin',
              avatar_url: null,
              is_active: true,
              role: 'ops',
              created_at: '2026-01-01T00:00:00Z',
              last_login_at: '2026-08-01T00:00:00Z',
            },
            role: 'ops',
            permissions: ['users.read'],
          })
        }
        return HttpResponse.json(
          { error: 'Unauthorized', code: 'AUTH_UNAUTHORIZED', details: {} },
          { status: 401 },
        )
      }),
    )
    setTokens({ access_token: 'stale-token', refresh_token: 'valid-refresh-token' })
    useSessionStore.setState({
      status: 'authed',
      user: null,
      role: 'super_admin',
      permissions: ['*'],
    })

    await expect(apiGet<MeResponse>('/api/v1/admin/me')).resolves.toMatchObject({
      role: 'ops',
    })

    // The refresh must not have torn the session down.
    expect(useSessionStore.getState().status).toBe('authed')
    expect(useSessionStore.getState().lastLogoutReason).toBeNull()
    expect(getTokens()?.access_token).toBe('refreshed-access-token')
    expect(meCalls).toBe(2) // original 401 + single retry with the fresh token
  })
})

/** An unsigned token in the shape of a Supabase JWT. */
function jwt(sub: string, issue: number): string {
  const encode = (value: object) => btoa(JSON.stringify(value)).replace(/=+$/, '')
  return `${encode({ alg: 'none' })}.${encode({ sub, issue })}.x`
}

describe('sessionStore while a refresh is in flight', () => {
  // A rejected refresh token stays latched in the client, so each test has its own.
  let testNumber = 0
  let oldRefresh = ''
  let refundsBy: string[] = []
  beforeEach(() => {
    refundsBy = []
    testNumber += 1
    oldRefresh = `old-refresh-${testNumber}`
  })

  /** An authed session whose request got a 401 and now waits on /auth/refresh. */
  async function startGatedRefresh(
    respond: () => Response,
    send: () => Promise<unknown> = () => apiGet('/api/v1/admin/audit'),
  ) {
    let release = (): void => undefined
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    let refreshStarted = false
    server.use(
      http.get('*/api/v1/admin/audit', ({ request }) =>
        request.headers.get('authorization') === `Bearer ${jwt('admin_1', 1)}`
          ? HttpResponse.json({ error: 'Unauthorized' }, { status: 401 })
          : HttpResponse.json({ items: [] }),
      ),
      http.post('*/api/v1/admin/subscriptions/user/u1/refund', ({ request }) => {
        refundsBy.push(request.headers.get('authorization') ?? '')
        return HttpResponse.json({ error: 'Unauthorized' }, { status: 401 })
      }),
      http.post('*/api/v1/auth/refresh', async () => {
        refreshStarted = true
        await gate
        return respond() as HttpResponse<null>
      }),
    )
    setTokens({ access_token: jwt('admin_1', 1), refresh_token: oldRefresh })
    useSessionStore.setState({ status: 'authed', role: 'super_admin', permissions: ['*'] })
    const outcome = send().then(
      () => 'ok',
      (error: unknown) => normalizeError(error).status,
    )
    await waitFor(() => expect(refreshStarted).toBe(true))
    return { outcome, release }
  }

  const rotated = () =>
    HttpResponse.json({
      data: { access_token: jwt('admin_1', 2), refresh_token: 'late-refresh' },
    })
  const rejected = () => HttpResponse.json({ error: 'Already used' }, { status: 401 })

  it.each(['manual', 'idle'] as const)(
    'a %s sign-out stays signed out when the refresh completes later',
    async (reason) => {
      const { outcome, release } = await startGatedRefresh(rotated)
      useSessionStore.getState().logout(reason)
      release()

      expect(await outcome).toBe(401)
      expect(getTokens()).toBeNull()
      expect(useSessionStore.getState()).toMatchObject({
        status: 'anon',
        lastLogoutReason: reason,
        error: null,
      })
    },
  )

  it.each([
    ['completes', rotated],
    ['is rejected', rejected],
  ])('a newer token pair survives when the old refresh %s', async (_name, respond) => {
    const { outcome, release } = await startGatedRefresh(respond)
    const newer = { access_token: jwt('admin_1', 3), refresh_token: 'newer-refresh' }
    setTokens(newer)
    release()

    expect(await outcome).toBe('ok')
    expect(getTokens()).toEqual(newer)
    expect(useSessionStore.getState().status).toBe('authed')
  })

  it.each([
    ['completes', rotated],
    ['is rejected', rejected],
  ])(
    'a request of the previous admin is not replayed by the next one when the old refresh %s',
    async (_name, respond) => {
      const { outcome, release } = await startGatedRefresh(respond, () =>
        apiPost('/api/v1/admin/subscriptions/user/u1/refund'),
      )
      useSessionStore.getState().logout()
      const next = { access_token: jwt('admin_2', 1), refresh_token: 'next-refresh' }
      setTokens(next)
      useSessionStore.setState({ status: 'authed' })
      release()

      expect(await outcome).toBe(401)
      expect(refundsBy).toEqual([`Bearer ${jwt('admin_1', 1)}`])
      expect(getTokens()).toEqual(next)
      expect(useSessionStore.getState().status).toBe('authed')
    },
  )

  it('a late 401 of the previous admin neither refreshes nor ends the next session', async () => {
    let refreshCalls = 0
    const next = { access_token: jwt('admin_2', 1), refresh_token: 'next-refresh' }
    server.use(
      http.post('*/api/v1/admin/subscriptions/user/u1/refund', () => {
        // The next admin signs in while this answer is on its way.
        setTokens(next)
        return HttpResponse.json({ error: 'Unauthorized' }, { status: 401 })
      }),
      http.post('*/api/v1/auth/refresh', () => {
        refreshCalls += 1
        return rejected()
      }),
    )
    setTokens({ access_token: jwt('admin_1', 1), refresh_token: oldRefresh })
    useSessionStore.setState({ status: 'authed' })

    await expect(apiPost('/api/v1/admin/subscriptions/user/u1/refund')).rejects.toMatchObject({
      status: 401,
    })
    expect(refreshCalls).toBe(0)
    expect(getTokens()).toEqual(next)
    expect(useSessionStore.getState().status).toBe('authed')
  })

  it.each(['AUTH_REFRESH_UNAVAILABLE', 'AUTH_REFRESH_TIMEOUT'])(
    'a 503 %s keeps the session and a later request recovers',
    async (code) => {
      const { outcome, release } = await startGatedRefresh(() =>
        HttpResponse.json({ error: 'Try again', code, details: {} }, { status: 503 }),
      )
      release()

      expect(await outcome).toBe(503)
      expect(useSessionStore.getState().status).toBe('authed')
      expect(getTokens()?.refresh_token).toBe(oldRefresh)

      server.use(http.post('*/api/v1/auth/refresh', rotated))
      await expect(apiGet('/api/v1/admin/audit')).resolves.toEqual({ items: [] })
      expect(useSessionStore.getState().status).toBe('authed')
      expect(getTokens()?.refresh_token).toBe('late-refresh')
    },
  )
})

it('a database outage behind a request keeps the session', async () => {
  setTokens({ access_token: 'a', refresh_token: 'r' })
  useSessionStore.setState({ status: 'authed' })
  server.use(
    http.get('*/api/v1/admin/audit', () =>
      HttpResponse.json(
        { error: 'User profile lookup failed', code: 'AUTH_PROFILE_LOOKUP_ERROR', details: {} },
        { status: 503 },
      ),
    ),
  )
  await expect(apiGet('/api/v1/admin/audit')).rejects.toMatchObject({ status: 503 })
  expect(useSessionStore.getState().status).toBe('authed')
  expect(getTokens()?.refresh_token).toBe('r')
})

describe('sessionStore when another tab changes the stored session', () => {
  const pair = (sub: string, issue: number, refresh: string) => ({
    access_token: jwt(sub, issue),
    refresh_token: refresh,
  })
  const denied = (status: number) => HttpResponse.json({ error: 'Rejected' }, { status })
  let run = 0

  /**
   * One tab holds admin_1's expired pair. Another tab acts either while the
   * first request runs or while the refresh runs. The server refuses admin_1's
   * first pair and requests without one, and accepts every later pair.
   */
  async function race(
    send: () => Promise<unknown>,
    options: {
      when: 'request' | 'refresh'
      act: () => void
      refreshStatus: number
      refusal?: number
    },
  ) {
    run += 1
    const calls = { request: 0, refresh: 0 }
    const expired = pair('admin_1', 1, `expired-refresh-${run}`)
    const answer = ({ request }: { request: Request }) => {
      calls.request += 1
      const sent = request.headers.get('authorization')
      if (sent === null) return denied(401)
      if (sent !== `Bearer ${expired.access_token}`) return undefined
      if (options.when === 'request') options.act()
      return denied(options.refusal ?? 401)
    }
    server.use(
      http.get('*/api/v1/admin/me', answer),
      http.get('*/api/v1/admin/audit', (info) => answer(info) ?? HttpResponse.json({ items: [] })),
      http.post('*/api/v1/auth/refresh', async ({ request }) => {
        calls.refresh += 1
        const { refresh_token } = (await request.json()) as { refresh_token: string }
        if (refresh_token !== expired.refresh_token) {
          return HttpResponse.json({ data: pair('admin_1', 9, `fresh-refresh-${run}`) })
        }
        if (options.when === 'refresh') options.act()
        return options.refreshStatus === 200
          ? HttpResponse.json({ data: pair('admin_1', 2, `rotated-refresh-${run}`) })
          : denied(options.refreshStatus)
      }),
    )
    setTokens(expired)
    const outcome = await send().then(
      (value) => value,
      (error: unknown) => normalizeError(error).status,
    )
    return { outcome, calls, expired }
  }

  const bootstrap = () => useSessionStore.getState().bootstrap()
  const moments = ['request', 'refresh'] as const
  const refreshStatuses = [200, 401, 403, 503]
  const cases = moments.flatMap((when) =>
    refreshStatuses.map((refreshStatus) => ({ when, refreshStatus })),
  )

  it.each(cases)(
    'bootstrap keeps the pair of the next admin (stored during the $when, refresh $refreshStatus)',
    async ({ when, refreshStatus }) => {
      const next = pair('admin_2', 1, 'next-refresh')
      const { outcome, calls } = await race(bootstrap, {
        when,
        refreshStatus,
        act: () => setTokens(next),
      })
      expect(getTokens()).toEqual(next)
      expect(calls.request).toBeLessThanOrEqual(2)
      // A 503 on the refresh proves nothing either way; the page offers a retry.
      const unproven = when === 'refresh' && refreshStatus === 503
      expect(outcome).toBe(unproven ? 'unavailable' : 'authed')
      expect(useSessionStore.getState().status).toBe(outcome)
    },
  )

  it.each(cases)(
    'bootstrap keeps a new pair of the same admin (stored during the $when, refresh $refreshStatus)',
    async ({ when, refreshStatus }) => {
      const { outcome } = await race(bootstrap, {
        when,
        refreshStatus,
        act: () => setTokens(pair('admin_1', 3, 'signed-in-again')),
      })
      const unproven = when === 'refresh' && refreshStatus === 503
      expect(outcome).toBe(unproven ? 'unavailable' : 'authed')
      expect(getTokens()).not.toBeNull()
    },
  )

  it.each(cases)(
    'a sign-out in another tab signs this tab out (during the $when, refresh $refreshStatus)',
    async ({ when, refreshStatus }) => {
      const unproven = when === 'refresh' && refreshStatus === 503

      expect((await race(bootstrap, { when, refreshStatus, act: clearTokens })).outcome).toBe(
        unproven ? 'unavailable' : 'anon',
      )
      expect(getTokens()).toBeNull()

      useSessionStore.setState({ status: 'authed', permissions: ['*'] })
      const { outcome, calls } = await race(() => apiGet('/api/v1/admin/audit'), {
        when,
        refreshStatus,
        act: clearTokens,
      })
      expect(outcome).toBe(unproven ? 503 : 401)
      expect(calls.request).toBe(1)
      expect(getTokens()).toBeNull()
      // Without an answer about the refresh, the next request notices the sign-out.
      if (unproven) await expect(apiGet('/api/v1/admin/me')).rejects.toBeDefined()
      expect(useSessionStore.getState().status).toBe('anon')
    },
  )

  it('a 403 for the previous admin does not end the session of the next one', async () => {
    const next = pair('admin_2', 1, 'next-refresh')
    const { outcome } = await race(bootstrap, {
      when: 'request',
      refreshStatus: 200,
      refusal: 403,
      act: () => setTokens(next),
    })
    expect(outcome).toBe('authed')
    expect(getTokens()).toEqual(next)
  })

  it.each([
    ['a sign-in keeps the new session', pair('admin_1', 3, 'signed-in-again'), 'authed'],
    ['a sign-out signs this tab out', null, 'anon'],
  ])('when a replay is refused while another tab acts, %s', async (_name, stored, result) => {
    run += 1
    const sent: (string | null)[] = []
    server.use(
      http.get('*/api/v1/admin/me', ({ request }) => {
        sent.push(request.headers.get('authorization'))
        if (sent.length === 2) {
          if (stored) setTokens(stored)
          else clearTokens()
        }
        return sent.length <= 2 ? denied(401) : undefined
      }),
      http.post('*/api/v1/auth/refresh', () =>
        HttpResponse.json({ data: pair('admin_1', 2, `replay-rotated-${run}`) }),
      ),
    )
    setTokens(pair('admin_1', 1, `before-replay-${run}`))
    expect(await bootstrap()).toBe(result)
    expect(sent.slice(0, 2)).toEqual([1, 2].map((issue) => `Bearer ${jwt('admin_1', issue)}`))
    expect(sent).toHaveLength(stored ? 3 : 2)
    expect(getTokens()).toEqual(stored)
    expect(useSessionStore.getState()).toMatchObject({
      status: result,
      lastLogoutReason: stored ? null : 'unauthorized',
    })
  })

  it('stops when the server refuses every token, even one it has just issued', async () => {
    let requests = 0
    let refreshes = 0
    server.use(
      http.get('*/api/v1/admin/me', () => {
        requests += 1
        return denied(401)
      }),
      http.post('*/api/v1/auth/refresh', () => {
        refreshes += 1
        return HttpResponse.json({ data: pair('admin_1', 10, `loop-${refreshes}`) })
      }),
    )
    setTokens(pair('admin_1', 1, 'loop-0'))
    expect(await bootstrap()).toBe('anon')
    expect({ requests, refreshes }).toEqual({ requests: 2, refreshes: 1 })
    expect(getTokens()).toBeNull()
  })

  it.each([
    ['the password is wrong', () => useSessionStore.getState().login('a@b.co', 'wrong-password')],
    ['Google sign-in was cancelled', () => useSessionStore.getState().handleOAuthCallback()],
  ])('a sign-in that fails because %s keeps the pair of another tab', async (_name, signIn) => {
    mockedGetSupabase.mockResolvedValue(fakeSupabaseClient())
    const other = pair('admin_2', 1, 'other-refresh')
    setTokens(other)
    await expect(signIn()).rejects.toBeDefined()
    expect(getTokens()).toEqual(other)
    expect(useSessionStore.getState().status).toBe('anon')
  })

  it.each([
    ['drops the pair it stored', null],
    ['keeps the pair another tab stored since', pair('admin_2', 1, 'other-refresh')],
  ])('a sign-in that fails after the password was accepted %s', async (_name, other) => {
    server.use(
      http.get('*/api/v1/admin/me', () => {
        if (other) setTokens(other)
        return denied(500)
      }),
    )
    await expect(
      useSessionStore.getState().login('admin@fitcheckaiapp.com', 'correct-horse'),
    ).rejects.toMatchObject({ status: 500 })
    expect(getTokens()).toEqual(other)
    expect(useSessionStore.getState().status).toBe('anon')
  })

  describe('while this tab shows an admin', () => {
    const me = (id: string) => ({
      user: { id, email: `${id}@example.com`, role: 'ops' },
      role: 'ops',
      permissions: [],
    })
    const show = (id: string) => {
      setTokens(pair(id, 1, `shown-${id}`))
      useSessionStore.setState({ ...me(id), status: 'authed' } as never)
    }
    const announce = () =>
      window.dispatchEvent(new StorageEvent('storage', { key: 'fitcheck_admin_tokens' }))

    it.each([
      ['another admin signs in', () => setTokens(pair('admin_2', 1, 'r2')), 'loading'],
      ['the admin signs out', clearTokens, 'loading'],
      ['the pair is refreshed', () => setTokens(pair('admin_1', 2, 'r1')), 'authed'],
    ])('the session is checked again only when it changed: %s', (_name, act, status) => {
      show('admin_1')
      act()
      announce()
      expect(useSessionStore.getState().status).toBe(status)
    })

    it.each(['anon', 'unavailable', 'loading'] as const)('%s is left alone', (status) => {
      show('admin_1')
      useSessionStore.setState({ status })
      setTokens(pair('admin_2', 1, 'r2'))
      announce()
      expect(useSessionStore.getState().status).toBe(status)
    })

    it.each([
      ['another admin signs in', () => setTokens(pair('admin_2', 1, 'r2')), 'authed', 'admin_2'],
      ['the admin signs out', clearTokens, 'anon', undefined],
    ])('a late answer does not show the old admin after %s', async (_name, act, result, id) => {
      const byToken = (request: Request) =>
        request.headers.get('authorization')?.includes(jwt('admin_2', 1)) ? 'admin_2' : 'admin_1'
      let calls = 0
      server.use(
        http.get('*/api/v1/admin/me', ({ request }) => {
          calls += 1
          if (calls === 1) act()
          return HttpResponse.json(me(byToken(request)))
        }),
      )
      setTokens(pair('admin_1', 1, 'r1'))
      expect(await bootstrap()).toBe(result)
      expect(useSessionStore.getState().user?.id).toBe(id)
    })
  })

  it('a new session refreshes its own token while the old refresh still runs', async () => {
    let releaseOld = (): void => undefined
    const gate = new Promise<void>((resolve) => {
      releaseOld = resolve
    })
    const presented: string[] = []
    const accepted = jwt('admin_2', 2)
    server.use(
      http.get('*/api/v1/admin/audit', ({ request }) =>
        request.headers.get('authorization') === `Bearer ${accepted}`
          ? HttpResponse.json({ items: [] })
          : denied(401),
      ),
      http.post('*/api/v1/auth/refresh', async ({ request }) => {
        const { refresh_token } = (await request.json()) as { refresh_token: string }
        presented.push(refresh_token)
        if (refresh_token === 'refresh-of-1') {
          await gate
          return HttpResponse.json({ data: pair('admin_1', 2, 'late') })
        }
        return HttpResponse.json({
          data: { access_token: accepted, refresh_token: 'rotated-of-2' },
        })
      }),
    )
    setTokens(pair('admin_1', 1, 'refresh-of-1'))
    useSessionStore.setState({ status: 'authed', permissions: ['*'] })
    const old = apiGet('/api/v1/admin/audit').catch((error: unknown) => normalizeError(error).status)
    await waitFor(() => expect(presented).toEqual(['refresh-of-1']))

    setTokens(pair('admin_2', 1, 'refresh-of-2'))
    const burst = Promise.all([1, 2, 3].map(() => apiGet('/api/v1/admin/audit')))
    await waitFor(() => expect(presented).toHaveLength(2))
    await expect(burst).resolves.toHaveLength(3)
    releaseOld()

    expect(await old).toBe(401)
    expect(presented).toEqual(['refresh-of-1', 'refresh-of-2'])
    expect(getTokens()).toEqual({ access_token: accepted, refresh_token: 'rotated-of-2' })
    expect(useSessionStore.getState().status).toBe('authed')
  })
})

describe('sessionStore.signInWithGoogle', () => {
  beforeEach(() => {
    mockedGetSupabase.mockResolvedValue(fakeSupabaseClient())
  })

  it('starts the Google OAuth flow with the admin callback redirect', async () => {
    const signInWithOAuth = vi.fn().mockResolvedValue({ data: {}, error: null })
    mockedGetSupabase.mockResolvedValue(fakeSupabaseClient({ signInWithOAuth }))

    await useSessionStore.getState().signInWithGoogle()

    expect(signInWithOAuth).toHaveBeenCalledWith({
      provider: 'google',
      options: { redirectTo: `${window.location.origin}/auth/callback` },
    })
  })

  it('throws when Supabase reports an OAuth error', async () => {
    const signInWithOAuth = vi
      .fn()
      .mockResolvedValue({ data: {}, error: { message: 'OAuth provider misconfigured' } })
    mockedGetSupabase.mockResolvedValue(fakeSupabaseClient({ signInWithOAuth }))

    await expect(useSessionStore.getState().signInWithGoogle()).rejects.toMatchObject({
      message: 'OAuth provider misconfigured',
    })
  })
})

describe('sessionStore.handleOAuthCallback', () => {
  it('syncs with the OAuth bearer token, stores tokens, and bootstraps authed', async () => {
    let syncAuth: string | null = null
    server.use(
      http.post('*/api/v1/auth/oauth/sync', ({ request }) => {
        syncAuth = request.headers.get('authorization')
        return HttpResponse.json({ data: { is_new_user: false }, message: 'OK' })
      }),
    )
    mockedGetSupabase.mockResolvedValue(
      fakeSupabaseClient({
        getSession: vi.fn().mockResolvedValue({ data: { session: oauthSession }, error: null }),
      }),
    )

    const result = await useSessionStore.getState().handleOAuthCallback()

    expect(result).toBe('authed')
    // The sync must carry the Supabase OAuth session token, not app tokens.
    expect(syncAuth).toBe('Bearer oauth-access-token')
    expect(getTokens()).toEqual({
      access_token: 'oauth-access-token',
      refresh_token: 'oauth-refresh-token',
    })
    expect(useSessionStore.getState().status).toBe('authed')
    expect(useSessionStore.getState().role).toBe('super_admin')
  })

  it('returns forbidden and drops the session when /me 403s (non-admin account)', async () => {
    server.use(
      http.get('*/api/v1/admin/me', () =>
        HttpResponse.json(
          { error: 'Forbidden', code: 'PERMISSION_DENIED', details: {} },
          { status: 403 },
        ),
      ),
    )
    mockedGetSupabase.mockResolvedValue(
      fakeSupabaseClient({
        getSession: vi.fn().mockResolvedValue({ data: { session: oauthSession }, error: null }),
      }),
    )

    const result = await useSessionStore.getState().handleOAuthCallback()

    expect(result).toBe('forbidden')
    expect(useSessionStore.getState().permissionDenied).toBe(true)
    expect(useSessionStore.getState().status).toBe('anon')
    expect(getTokens()).toBeNull()
  })

  it('throws OAUTH_NO_SESSION when the redirect returned no session (cancelled)', async () => {
    mockedGetSupabase.mockResolvedValue(fakeSupabaseClient())

    await expect(useSessionStore.getState().handleOAuthCallback()).rejects.toMatchObject({
      code: 'OAUTH_NO_SESSION',
    })
    expect(useSessionStore.getState().status).toBe('anon')
    expect(useSessionStore.getState().permissionDenied).toBe(false)
    expect(getTokens()).toBeNull()
  })

  it('clears state and tokens when the profile sync fails', async () => {
    server.use(
      http.post('*/api/v1/auth/oauth/sync', () =>
        HttpResponse.json({ error: 'boom', code: 'INTERNAL_ERROR', details: {} }, { status: 500 }),
      ),
    )
    mockedGetSupabase.mockResolvedValue(
      fakeSupabaseClient({
        getSession: vi.fn().mockResolvedValue({ data: { session: oauthSession }, error: null }),
      }),
    )

    await expect(useSessionStore.getState().handleOAuthCallback()).rejects.toMatchObject({
      code: 'INTERNAL_ERROR',
      status: 500,
    })
    expect(useSessionStore.getState().status).toBe('anon')
    expect(useSessionStore.getState().permissionDenied).toBe(false)
    expect(getTokens()).toBeNull()
  })
})

describe('sessionStore logout', () => {
  it('clears state and tokens, records the reason', () => {
    setTokens({ access_token: 't', refresh_token: 'r' })
    useSessionStore.setState({
      status: 'authed',
      user: null,
      role: 'ops',
      permissions: ['users.view'],
    })
    useSessionStore.getState().logout('idle')
    const state = useSessionStore.getState()
    expect(state.status).toBe('anon')
    expect(state.lastLogoutReason).toBe('idle')
    expect(state.permissions).toEqual([])
    expect(getTokens()).toBeNull()
  })

  it('revocation call carries refresh_token + Bearer access token captured BEFORE clearing', async () => {
    let capturedBody: { refresh_token?: string } | null = null
    let capturedAuth: string | null = null
    server.use(
      http.post('*/api/v1/auth/logout', async ({ request }) => {
        capturedBody = (await request.json()) as { refresh_token?: string }
        capturedAuth = request.headers.get('authorization')
        return new HttpResponse(null, { status: 204 })
      }),
    )
    setTokens({ access_token: 'access-123', refresh_token: 'refresh-456' })
    useSessionStore.setState({
      status: 'authed',
      user: null,
      role: 'ops',
      permissions: ['users.view'],
    })

    useSessionStore.getState().logout('manual')

    // The request must carry the token snapshot taken before the store
    // cleared them — by request time local tokens are already gone, so a
    // post-clear getTokens() implementation would send neither header nor
    // body values.
    await waitFor(() => {
      expect(capturedBody?.refresh_token).toBe('refresh-456')
      expect(capturedAuth).toBe('Bearer access-123')
    })
    expect(useSessionStore.getState().status).toBe('anon')
    expect(useSessionStore.getState().lastLogoutReason).toBe('manual')
    expect(getTokens()).toBeNull()
  })

  it('skips the revocation call entirely when there are no tokens to revoke', async () => {
    let logoutCalls = 0
    server.use(
      http.post('*/api/v1/auth/logout', () => {
        logoutCalls += 1
        return new HttpResponse(null, { status: 204 })
      }),
    )
    useSessionStore.getState().logout('manual')
    await new Promise((resolve) => setTimeout(resolve, 10))
    expect(logoutCalls).toBe(0)
  })

  it('touch updates idleSince only while authed', () => {
    useSessionStore.setState({ status: 'authed', idleSince: 1000 })
    useSessionStore.getState().touch()
    expect(useSessionStore.getState().idleSince).toBeGreaterThan(1000)
    useSessionStore.setState({ status: 'anon', idleSince: 1000 })
    useSessionStore.getState().touch()
    expect(useSessionStore.getState().idleSince).toBe(1000)
  })
})
