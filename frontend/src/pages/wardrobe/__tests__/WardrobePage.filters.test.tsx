/** Closet filters end with the closet page: other pages always see the whole closet. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, Outlet, RouterProvider } from 'react-router-dom'
import { act, StrictMode } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'

vi.mock('@/api/items', () => ({ getItems: vi.fn(), getItem: vi.fn(), findSimilarItems: vi.fn() }))
vi.mock('@/api/outfits', () => ({
  getOutfits: vi.fn().mockResolvedValue({ outfits: [], total: 0, has_next: false }),
}))
vi.mock('@/api/client', () => ({
  apiClient: { get: vi.fn().mockRejectedValue(new Error('offline')) },
  skipToast: {},
  refreshTokens: vi.fn(),
}))

import { getItems } from '@/api/items'
import DashboardPage from '@/pages/DashboardPage'
import OutfitsPage from '@/pages/outfits/OutfitsPage'
import RecommendationsPage from '@/pages/recommendations/RecommendationsPage'
import WardrobePage from '@/pages/wardrobe/WardrobePage'
import { clearRequestCache } from '@/lib/requestCache'
import { useClosetStore } from '@/stores/wardrobeStore'
import { TooltipProvider } from '@/components/ui/tooltip'
import type { Item } from '@/types'

const item = (id: string, is_favorite: boolean) =>
  ({
    id, name: id, category: 'tops', colors: [], materials: [], seasonal_tags: [], occasion_tags: [],
    tags: [], images: [], condition: 'clean', is_favorite, usage_times_worn: 0,
    created_at: '2026-06-01T00:00:00.000Z',
  }) as unknown as Item
const closet = [item('plain', false), item('loved', true)]

const openCloset = async (strict = false) => {
  const router = createMemoryRouter(
    [
      {
        element: <Outlet />,
        children: [
          { path: '/wardrobe', element: <WardrobePage /> },
          { path: '/dashboard', element: <DashboardPage /> },
          { path: '/outfits', element: <OutfitsPage /> },
          { path: '/recommendations', element: <RecommendationsPage /> },
        ],
      },
    ],
    { initialEntries: ['/wardrobe?favorites=true'] },
  )
  const app = <TooltipProvider><RouterProvider router={router} /></TooltipProvider>
  render(strict ? <StrictMode>{app}</StrictMode> : app)
  await screen.findByRole('button', { name: 'loved' })
  expect(useClosetStore.getState().items).toHaveLength(1)
  return router
}

beforeEach(() => {
  cleanup()
  clearRequestCache()
  useClosetStore.getState().reset()
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.mocked(getItems).mockImplementation(async (filters) => {
    const items = filters?.is_favorite ? closet.filter((i) => i.is_favorite) : closet
    return { items, total: items.length, page: 1, total_pages: 1, has_prev: false, has_next: false }
  })
})

it.each(['/dashboard', '/outfits', '/recommendations'])('%s gets the whole closet after a filtered visit', async (path) => {
  const router = await openCloset()
  await act(() => router.navigate(path))
  await waitFor(() => expect(useClosetStore.getState().items).toHaveLength(2))
  expect(useClosetStore.getState().totalItems).toBe(2)
})

it.each([false, true])('Back to a favorites link still shows favorites (StrictMode %s)', async (strict) => {
  const router = await openCloset(strict)
  await act(() => router.navigate('/outfits'))
  await waitFor(() => expect(useClosetStore.getState().items).toHaveLength(2))

  await act(() => router.navigate(-1))
  await screen.findByRole('button', { name: 'loved' })
  await waitFor(() => expect(useClosetStore.getState().items).toHaveLength(1))
  expect(screen.queryByRole('button', { name: 'plain' })).not.toBeInTheDocument()
})
