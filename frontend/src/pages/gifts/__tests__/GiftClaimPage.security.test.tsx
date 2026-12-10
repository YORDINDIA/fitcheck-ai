import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import GiftClaimPage from '../GiftClaimPage'

const { claimGift, getPublicGift } = vi.hoisted(() => ({
  claimGift: vi.fn(),
  getPublicGift: vi.fn(),
}))

vi.mock('@/api/gifts', () => ({
  claimGift,
  getPublicGift,
  giftErrorMessage: (error: unknown, fallback: string) =>
    typeof error === 'string' ? error : fallback,
}))

vi.mock('@/components/gifts/GiftCardPreview', () => ({
  GiftCardPreview: () => <div data-testid="gift-card-preview" />,
}))

vi.mock('@/components/seo', () => ({ SEO: () => null }))

vi.mock('@/lib/gift-claim-credential', () => ({
  captureGiftClaimCredentialFromLocation: () => null,
  forgetGiftClaimCredential: vi.fn(),
  readGiftClaimCredential: () => '',
}))

vi.mock('@/stores/authStore', () => ({
  useAuthStore: <T,>(selector: (state: { user: { email_verified: boolean } }) => T) =>
    selector({ user: { email_verified: true } }),
  useIsAuthenticated: () => true,
}))

describe('GiftClaimPage credential safety', () => {
  beforeEach(() => {
    claimGift.mockReset()
    getPublicGift.mockReset()
    getPublicGift.mockResolvedValue({
      public_id: 'gift-123',
      from_name: 'Sam',
      to_name: 'Alex',
      duration_months: 1,
      retail_value_cents: 1200,
      status: 'issued',
      created_at: '2026-08-29T00:00:00Z',
      artwork_version: 1,
      og_image_url: '/gift.png',
    })
  })

  it('excludes the printed gift credential field from session recording', async () => {
    render(
      <MemoryRouter initialEntries={['/gift/gift-123']}>
        <Routes>
          <Route path="/gift/:publicId" element={<GiftClaimPage />} />
        </Routes>
      </MemoryRouter>,
    )

    expect(
      await screen.findByRole('textbox', { name: 'Enter a code from a legacy gift' }),
    ).toHaveClass('ph-no-capture')
  })

  it('explains the verified-email rule for named gifts', async () => {
    render(
      <MemoryRouter initialEntries={['/gift/gift-123']}>
        <Routes>
          <Route path="/gift/:publicId" element={<GiftClaimPage />} />
        </Routes>
      </MemoryRouter>,
    )

    expect(
      await screen.findByText(/Named gifts can only be claimed by the recipient's verified email\./),
    ).toBeInTheDocument()
  })

  it('ignores a public-gift response superseded by route navigation', async () => {
    let resolveFirst!: (value: Record<string, unknown>) => void
    let resolveSecond!: (value: Record<string, unknown>) => void
    const first = new Promise<Record<string, unknown>>((resolve) => {
      resolveFirst = resolve
    })
    const second = new Promise<Record<string, unknown>>((resolve) => {
      resolveSecond = resolve
    })
    getPublicGift.mockReset()
    getPublicGift.mockReturnValueOnce(first)
    getPublicGift.mockReturnValueOnce(second)

    function NavigateToSecondGift() {
      const navigate = useNavigate()
      return <button onClick={() => navigate('/gift/gift-456')}>Next gift</button>
    }

    render(
      <MemoryRouter initialEntries={['/gift/gift-123']}>
        <NavigateToSecondGift />
        <Routes>
          <Route path="/gift/:publicId" element={<GiftClaimPage />} />
        </Routes>
      </MemoryRouter>,
    )

    await waitFor(() => expect(getPublicGift).toHaveBeenCalledWith('gift-123'))
    fireEvent.click(screen.getByRole('button', { name: 'Next gift' }))
    await waitFor(() => expect(getPublicGift).toHaveBeenCalledWith('gift-456'))

    await act(async () => {
      resolveSecond({
        public_id: 'gift-456',
        from_name: 'Second sender',
        to_name: 'Alex',
        duration_months: 1,
        retail_value_cents: 1200,
        status: 'issued',
        created_at: '2026-08-29T00:00:00Z',
        artwork_version: 1,
        og_image_url: '/gift.png',
      })
    })
    await act(async () => {
      resolveFirst({
        public_id: 'gift-123',
        from_name: 'First sender',
        to_name: 'Alex',
        duration_months: 1,
        retail_value_cents: 1200,
        status: 'issued',
        created_at: '2026-08-29T00:00:00Z',
        artwork_version: 1,
        og_image_url: '/gift.png',
      })
    })

    expect(await screen.findByText('Second sender made this for you.')).toBeInTheDocument()
    expect(screen.queryByText('First sender made this for you.')).not.toBeInTheDocument()
  })

  it('submits a claim once when clicked twice before React rerenders', async () => {
    let resolveClaim!: (value: Record<string, unknown>) => void
    claimGift.mockReturnValueOnce(new Promise((resolve) => { resolveClaim = resolve }))

    render(
      <MemoryRouter initialEntries={['/gift/gift-123']}>
        <Routes>
          <Route path="/gift/:publicId" element={<GiftClaimPage />} />
        </Routes>
      </MemoryRouter>,
    )

    const code = await screen.findByRole('textbox', { name: 'Enter a code from a legacy gift' })
    fireEvent.change(code, { target: { value: 'GIFT-CODE' } })
    const button = screen.getByRole('button', { name: 'Accept 1 month of Pro' })
    await act(async () => {
      fireEvent.click(button)
      fireEvent.click(button)
    })

    expect(claimGift).toHaveBeenCalledTimes(1)
    await act(async () => {
      resolveClaim({
        voucher: { public_id: 'gift-123', from_name: 'Sam', to_name: 'Alex', duration_months: 1, status: 'claimed', retail_value_cents: 1200, created_at: '2026-08-29T00:00:00Z', artwork_version: 1, og_image_url: '/gift.png' },
        entitlement_status: 'active',
        queued_count: 0,
        queued_months: 0,
      })
    })
  })

  it('refreshes the voucher when the claim reports a terminal status', async () => {
    const issued = {
      public_id: 'gift-123',
      from_name: 'Sam',
      to_name: 'Alex',
      duration_months: 1,
      retail_value_cents: 1200,
      status: 'issued',
      created_at: '2026-08-29T00:00:00Z',
      artwork_version: 1,
      og_image_url: '/gift.png',
    }
    getPublicGift.mockResolvedValueOnce(issued).mockResolvedValueOnce({ ...issued, status: 'claimed' })
    claimGift.mockRejectedValueOnce('This gift has already been claimed')

    render(
      <MemoryRouter initialEntries={['/gift/gift-123']}>
        <Routes>
          <Route path="/gift/:publicId" element={<GiftClaimPage />} />
        </Routes>
      </MemoryRouter>,
    )

    const code = await screen.findByRole('textbox', { name: 'Enter a code from a legacy gift' })
    fireEvent.change(code, { target: { value: 'GIFT-CODE' } })
    fireEvent.click(screen.getByRole('button', { name: 'Accept 1 month of Pro' }))

    await waitFor(() => expect(getPublicGift).toHaveBeenCalledTimes(2))
    expect(await screen.findByText('This gift has been claimed')).toBeInTheDocument()
  })
})
