import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { getWeatherRecommendations, getShoppingRecommendations } = vi.hoisted(() => ({
  getWeatherRecommendations: vi.fn(),
  getShoppingRecommendations: vi.fn(),
}))

vi.mock('@/api/recommendations', () => ({
  findMatchingItems: vi.fn().mockResolvedValue({ matches: [], complete_looks: [] }),
  getAstrologyRecommendations: vi.fn(),
  getCompleteLookSuggestions: vi.fn().mockResolvedValue([]),
  getShoppingRecommendations,
  getWeatherRecommendations,
}))

vi.mock('@/stores/wardrobeStore', () => ({
  useClosetStore: (selector: (state: Record<string, unknown>) => unknown) =>
    selector({
      items: [{ id: 'item-1', name: 'Shirt', category: 'tops', colors: [], materials: [], seasonal_tags: [], occasion_tags: [], tags: [], condition: 'clean', is_favorite: false, usage_times_worn: 0, images: [] }],
      isLoading: false,
      error: null,
      fetchItems: vi.fn(),
    }),
}))

vi.mock('@/components/ui/use-toast', () => ({ useToast: () => ({ toast: vi.fn() }) }))
vi.mock('@/lib/analytics', () => ({ ensureSessionRecording: vi.fn(), trackEvent: vi.fn() }))
vi.mock('@/lib/outfit-generator', () => ({ generateFallbackOutfits: vi.fn().mockReturnValue([]) }))

import RecommendationsPage from '../RecommendationsPage'

describe('recommendation request ordering', () => {
  beforeEach(() => vi.clearAllMocks())

  it('keeps the newest weather response when requests overlap', async () => {
    let resolveFirst!: (value: Record<string, unknown>) => void
    let resolveSecond!: (value: Record<string, unknown>) => void
    getWeatherRecommendations
      .mockReturnValueOnce(new Promise((resolve) => { resolveFirst = resolve }))
      .mockReturnValueOnce(new Promise((resolve) => { resolveSecond = resolve }))

    render(<MemoryRouter initialEntries={['/recommendations?tab=weather']}><RecommendationsPage /></MemoryRouter>)
    const button = screen.getByRole('button', { name: 'Get Recommendations' })
    await act(async () => { fireEvent.click(button); fireEvent.click(button) })
    await act(async () => resolveFirst({ temperature: 10, temp_category: 'mild', weather_state: 'clear', notes: [], preferred_categories: [], additional_items: [] }))
    await act(async () => resolveSecond({ temperature: 24, temp_category: 'mild', weather_state: 'clear', notes: [], preferred_categories: [], additional_items: [] }))
    await waitFor(() => expect(screen.getByText('24°C')).toBeInTheDocument())
    expect(screen.queryByText('10°C')).not.toBeInTheDocument()
  })

  it('keeps the newest shopping response when requests overlap', async () => {
    let resolveFirst!: (value: Array<Record<string, unknown>>) => void
    let resolveSecond!: (value: Array<Record<string, unknown>>) => void
    getShoppingRecommendations
      .mockReturnValueOnce(new Promise((resolve) => { resolveFirst = resolve }))
      .mockReturnValueOnce(new Promise((resolve) => { resolveSecond = resolve }))

    render(<MemoryRouter initialEntries={['/recommendations?tab=shopping']}><RecommendationsPage /></MemoryRouter>)
    const button = screen.getByRole('button', { name: 'Get Suggestions' })
    await act(async () => { fireEvent.click(button); fireEvent.click(button) })
    await act(async () => resolveFirst([{ category: 'old', description: 'Old result', priority: 'low' }]))
    await act(async () => resolveSecond([{ category: 'new', description: 'New result', priority: 'high' }]))
    await waitFor(() => expect(screen.getByText('New result')).toBeInTheDocument())
    expect(screen.queryByText('Old result')).not.toBeInTheDocument()
  })
})
