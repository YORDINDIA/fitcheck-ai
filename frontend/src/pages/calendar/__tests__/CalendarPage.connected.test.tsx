/** "Local calendar active" belongs to the user, not to one access token. */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

vi.mock('@/api/calendar', () => ({
  connectCalendar: vi.fn().mockResolvedValue({}),
  getCalendarEvents: vi.fn().mockResolvedValue([]),
}))
vi.mock('@/api/users', () => ({
  getCurrentUser: vi.fn().mockRejectedValue(new Error('offline')),
  getUserSettings: vi.fn().mockResolvedValue({}),
  updateUserSettings: vi.fn(),
}))
vi.mock('@/components/calendar/CalendarView', () => ({ CalendarView: () => null }))
vi.mock('@/stores/outfitStore', () => ({
  useOutfitStore: (pick: (s: object) => unknown) => pick({ outfits: [], fetchOutfits: vi.fn() }),
}))

import CalendarPage from '../CalendarPage'
import { setTokens } from '@/lib/auth'
import { useAuthStore } from '@/stores/authStore'
import type { User } from '@/types'

const signIn = (id: string, access_token: string) => {
  setTokens({ access_token, refresh_token: 'r' })
  useAuthStore.setState({ user: { id } as User, isAuthenticated: true })
}

beforeEach(() => localStorage.clear())

it('stays connected after a token refresh, but not for another account', async () => {
  signIn('user-1', 'token-1')
  render(<CalendarPage />)
  fireEvent.click(screen.getByRole('button', { name: 'Enable local calendar' }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Local calendar active' })).toBeDisabled())
  expect(Object.keys(localStorage).join()).not.toContain('token-1')

  cleanup()
  signIn('user-1', 'token-2')
  render(<CalendarPage />)
  expect(screen.getByRole('button', { name: 'Local calendar active' })).toBeDisabled()

  cleanup()
  signIn('user-2', 'token-3')
  render(<CalendarPage />)
  expect(screen.getByRole('button', { name: 'Enable local calendar' })).toBeEnabled()
})
