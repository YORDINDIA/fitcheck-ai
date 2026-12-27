import { act } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { SessionTimeoutProvider } from './SessionTimeoutProvider'

import { clearTokens, setTokens } from '@/shared/api/tokens'
import { IDLE_CHECK_INTERVAL_MS, IDLE_TIMEOUT_MS, IDLE_WARNING_MS } from '@/shared/lib/constants'
import { useSessionStore } from '@/shared/stores/sessionStore'
import { renderWithProviders } from '@/test/utils'

const routes = [
  { path: '/dashboard', element: <SessionTimeoutProvider /> },
  { path: '/login', element: <div>login-marker</div> },
]

/** Bootstraps a real session, so the store's own idle watcher is running. */
async function renderAuthed() {
  setTokens({ access_token: 't', refresh_token: 'r' })
  await useSessionStore.getState().bootstrap()
  return renderWithProviders(<SessionTimeoutProvider />, {
    routes,
    initialEntries: ['/dashboard'],
  })
}

function idle(ms: number): void {
  act(() => {
    vi.advanceTimersByTime(ms)
  })
}

describe('SessionTimeoutProvider', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
  })

  afterEach(() => {
    useSessionStore.getState().logout()
    clearTokens()
    vi.useRealTimers()
  })

  it('warns once per idle period and again after the user comes back', async () => {
    const warning = vi.spyOn(toast, 'warning')
    await renderAuthed()

    idle(IDLE_WARNING_MS + 2 * IDLE_CHECK_INTERVAL_MS)
    expect(warning).toHaveBeenCalledTimes(1)

    act(() => {
      window.dispatchEvent(new Event('pointerdown'))
    })
    idle(IDLE_WARNING_MS - IDLE_CHECK_INTERVAL_MS)
    expect(warning).toHaveBeenCalledTimes(1)
    idle(2 * IDLE_CHECK_INTERVAL_MS)
    expect(warning).toHaveBeenCalledTimes(2)
    expect(useSessionStore.getState().status).toBe('authed')
  })

  it('goes to /login?reason=idle after a single idle logout by the store', async () => {
    const { router } = await renderAuthed()
    const logout = vi.spyOn(useSessionStore.getState(), 'logout')

    idle(IDLE_TIMEOUT_MS + IDLE_CHECK_INTERVAL_MS)

    expect(logout).toHaveBeenCalledTimes(1)
    expect(logout).toHaveBeenCalledWith('idle')
    expect(router.state.location.pathname + router.state.location.search).toBe(
      '/login?reason=idle',
    )
  })
})
