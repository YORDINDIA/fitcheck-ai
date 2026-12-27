import { renderToString } from 'react-dom/server'
import type { ReactNode } from 'react'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const noop = vi.fn()
let closetItems: unknown[] = []

function TestRouter({ children }: { children: ReactNode }) {
  return <>{children}</>
}

vi.mock('react-router-dom', () => ({
  Link: ({ children, to }: { children: ReactNode; to: string }) => <a href={to}>{children}</a>,
  useNavigate: () => noop,
}))

vi.mock('@/stores/wardrobeStore', () => ({
  useClosetStore: (selector: (state: Record<string, unknown>) => unknown) =>
    selector({
      items: closetItems,
      fetchItems: noop,
      isLoading: false,
      error: null,
      totalItems: 0,
    }),
}))

vi.mock('@/stores/outfitStore', () => ({
  useOutfitStore: (selector: (state: Record<string, unknown>) => unknown) =>
    selector({
      outfits: [],
      fetchOutfits: noop,
      isLoading: false,
      error: null,
      totalOutfits: 0,
    }),
}))

vi.mock('@/stores/authStore', () => ({
  useCurrentUser: () => ({
    id: 'user-1',
    email: 'taylor@example.com',
    email_verified: true,
    full_name: 'Taylor',
  }),
  useUserAvatar: () => null,
  useUserDisplayName: () => 'Taylor',
}))

vi.mock('@/stores/subscriptionStore', () => ({
  useIsNearLimit: () => ({ extractions: false, generations: false }),
  useSubscriptionStore: (selector: (state: Record<string, unknown>) => unknown) =>
    selector({ fetchUsage: noop }),
}))

vi.mock('@/stores/jobUiStore', () => ({
  useJobUiStore: (selector: (state: Record<string, unknown>) => unknown) =>
    selector({ setJob: noop, clearJob: noop }),
}))

vi.mock('@/components/dashboard/ReferralBanner', () => ({
  ReferralBanner: () => <div data-testid="referral-banner">Referral</div>,
  useReferralBannerDismissal: () => ({ isDismissed: false, dismiss: noop }),
}))

vi.mock('@/components/dashboard/GiftPriorityCard', () => ({
  GiftPriorityCard: () => <div data-testid="gift-priority">Gift priority</div>,
  resolveGiftPriority: (summary: unknown) => summary,
}))

vi.mock('@/components/dashboard/ActivationChecklist', () => ({
  ActivationChecklist: () => <div />,
}))

vi.mock('@/components/dashboard/StatCard', () => ({
  StatCard: () => <div />,
}))

vi.mock('@/components/wardrobe/BatchExtractionFlow', () => ({
  BatchExtractionFlow: () => <div />,
}))

vi.mock('@/components/ui/button', () => ({
  Button: ({ children }: { children: React.ReactNode }) => <button>{children}</button>,
}))

vi.mock('@/components/ui/error-state', () => ({
  ErrorState: () => <div />,
}))

vi.mock('@/hooks/useImageWithFallback', () => ({
  thumbnailErrorFallback: () => noop,
}))

vi.mock('@/api/gifts', () => ({
  getGiftDashboardSummary: vi.fn(),
}))

vi.mock('@/lib/feature-flags', () => ({
  FEATURES: { gifts: true },
}))

import DashboardPage from '../DashboardPage'
import { getGiftDashboardSummary } from '@/api/gifts'

describe('DashboardPage gift priority', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('does not render referral before the initial gift summary resolves', () => {
    const markup = renderToString(
      <TestRouter>
        <DashboardPage />
      </TestRouter>,
    )

    // Initial markup: neither the referral fallback nor a resolved gift CTA.
    expect(markup).not.toContain('referral-banner')
    expect(markup).not.toContain('gifts?claim=')
    expect(markup).not.toContain('gifts?mode=complimentary')
  })

  it('falls back to referral when the gift summary request fails', async () => {
    vi.mocked(getGiftDashboardSummary).mockRejectedValueOnce(new Error('summary unavailable'))

    render(
      <TestRouter>
        <DashboardPage />
      </TestRouter>,
    )

    expect(screen.queryByTestId('referral-banner')).not.toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('referral-banner')).toBeInTheDocument())
  })
})

describe('DashboardPage order', () => {
  const place = (el: HTMLElement) => [...document.body.querySelectorAll('*')].indexOf(el)
  const open = async (summary: unknown) => {
    vi.mocked(getGiftDashboardSummary).mockResolvedValueOnce(summary as never)
    render(<DashboardPage />)
    return {
      gift: await screen.findByTestId('gift-priority'),
      recent: screen.getByRole('region', { name: 'Recent items' }),
      actions: screen.getByRole('region', { name: 'Quick actions' }),
    }
  }

  beforeEach(() => {
    cleanup()
    closetItems = [{ id: 'i1', name: 'Shirt', category: 'tops', images: [], usage_times_worn: 0, created_at: '2026-06-01' }]
  })

  it('shows recent items, then every action once, then the offer to invite', async () => {
    const { gift, recent, actions } = await open({ allowance: { remaining_count: 2 } })
    expect(place(recent)).toBeLessThan(place(actions))
    expect(place(actions)).toBeLessThan(place(gift))
    expect(within(actions).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual([
      '/outfits/new', '/recommendations', '/try-on', '/photoshoot', '/calendar',
    ])
    expect(within(actions).getByRole('button', { name: /add item/i })).toBeInTheDocument()
  })

  it('keeps a gift that waits to be claimed at the top', async () => {
    const { gift, recent } = await open({ incoming: { id: 'g1' }, incomingCount: 1 })
    expect(place(gift)).toBeLessThan(place(recent))
  })
})
