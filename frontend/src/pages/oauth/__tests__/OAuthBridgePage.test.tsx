import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { getSupabase, trackEvent, useAuthStore, authState } = vi.hoisted(() => {
  const state: {
    hasHydrated: boolean
    isAuthenticated: boolean
    tokens: { access_token: string; refresh_token?: string } | null
    refreshToken: ReturnType<typeof vi.fn>
  } = {
    hasHydrated: true,
    isAuthenticated: true,
    tokens: {
      access_token: 'app-access-token',
      refresh_token: 'app-refresh-token',
    },
    refreshToken: vi.fn(),
  }
  const store = Object.assign(
    <T,>(selector: (value: typeof state) => T) => selector(state),
    { getState: () => state },
  )
  return {
    authState: state,
    getSupabase: vi.fn(),
    trackEvent: vi.fn(),
    useAuthStore: store,
  }
})

vi.mock('@/lib/supabase', () => ({ getSupabase }))
vi.mock('@/lib/analytics', () => ({ trackEvent }))
vi.mock('@/stores/authStore', () => ({ useAuthStore }))
vi.mock('@/lib/auth', () => ({ getTokens: () => authState.tokens }))

import OAuthBridgePage from '../OAuthBridgePage'

describe('OAuthBridgePage', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  beforeEach(() => {
    authState.hasHydrated = true
    authState.isAuthenticated = true
    authState.tokens = {
      access_token: 'app-access-token',
      refresh_token: 'app-refresh-token',
    }
    authState.refreshToken.mockReset()
    getSupabase.mockReset()
    getSupabase.mockRejectedValue(new Error('No browser SDK session'))
    trackEvent.mockReset()
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        json: async () => ({ error_description: 'Authorization denied' }),
      }),
    )
  })

  it('uses the app auth-store token when the Supabase browser session is absent', async () => {
    render(
      <MemoryRouter initialEntries={['/oauth/bridge?state=txn-1']}>
        <OAuthBridgePage />
      </MemoryRouter>,
    )

    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))
    const [, options] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0]

    expect(JSON.parse(options.body)).toEqual({
      state: 'txn-1',
      access_token: 'app-access-token',
    })
  })

  it('refreshes a malformed app auth-store token before OAuth completion', async () => {
    authState.tokens = {
      access_token: 'not-a-jwt',
      refresh_token: 'app-refresh-token',
    }
    authState.refreshToken.mockImplementation(async () => {
      authState.tokens = {
        access_token: 'refreshed-access-token',
        refresh_token: 'rotated-refresh-token',
      }
    })

    render(
      <MemoryRouter initialEntries={['/oauth/bridge?state=txn-2']}>
        <OAuthBridgePage />
      </MemoryRouter>,
    )

    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))
    expect(authState.refreshToken).toHaveBeenCalledTimes(1)
    const [, options] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0]
    expect(JSON.parse(options.body)).toEqual({
      state: 'txn-2',
      access_token: 'refreshed-access-token',
    })
  })

  it.each([
    ['shows the error, not a sign-in prompt, when the refresh could not complete', true, 'Authorization failed'],
    ['prompts for sign-in when the refresh token was rejected', false, 'Sign in to continue'],
  ])('%s', async (_name, staysSignedIn, heading) => {
    authState.tokens = { access_token: 'not-a-jwt', refresh_token: 'app-refresh-token' }
    authState.refreshToken.mockImplementation(async () => {
      authState.isAuthenticated = staysSignedIn
      throw new Error('Network Error')
    })
    render(
      <MemoryRouter initialEntries={['/oauth/bridge?state=txn-4']}>
        <OAuthBridgePage />
      </MemoryRouter>,
    )
    expect(await screen.findByRole('heading', { name: heading })).toBeInTheDocument()
    expect(fetch).not.toHaveBeenCalled()
  })

  it('prompts for sign-in instead of posting an opaque token without refresh credentials', async () => {
    authState.tokens = { access_token: 'not-a-jwt' }

    render(
      <MemoryRouter initialEntries={['/oauth/bridge?state=txn-3']}>
        <OAuthBridgePage />
      </MemoryRouter>,
    )

    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Sign in to continue' })).toBeInTheDocument(),
    )
    expect(authState.refreshToken).not.toHaveBeenCalled()
    expect(fetch).not.toHaveBeenCalled()
  })
})
