import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import type { RouteObject } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { SubscriptionsPage } from './SubscriptionsPage'

import * as csv from '@/shared/lib/csv'
import { useSessionStore } from '@/shared/stores/sessionStore'
import { createSubscriptionsHandlers } from '@/test/msw/handlers/subscriptions'
import { server } from '@/test/msw/server'
import { renderWithProviders } from '@/test/utils'

const routes: RouteObject[] = [
  { path: '/subscriptions', element: <SubscriptionsPage /> },
  { path: '/users/:id', element: <div>user-detail-marker</div> },
]

function renderSubscriptions(initialEntry = '/subscriptions') {
  return renderWithProviders(<SubscriptionsPage />, { routes, initialEntries: [initialEntry] })
}

function authedAs(permissions: string[]): void {
  useSessionStore.setState({ status: 'authed', role: 'super_admin', permissions })
}

describe('SubscriptionsPage', () => {
  beforeEach(() => {
    authedAs(['*'])
  })

  it('renders list amounts (display dollars from the list endpoint)', async () => {
    const { handlers } = createSubscriptionsHandlers()
    server.use(...handlers)
    renderSubscriptions()

    expect(await screen.findByText('alice@example.com')).toBeInTheDocument()
    // Backend list amounts are display dollars (alice $19.99, bob $8.99, dave $19.99).
    expect(screen.getAllByText('$19.99').length).toBeGreaterThan(0)
    expect(screen.getByText('$8.99')).toBeInTheDocument()
    // Store-billed row (amount null) renders an em dash, not "$0".
    expect(screen.getAllByText('—').length).toBeGreaterThan(0)
  })

  it('says under Renewal which subscriptions renew and which end', async () => {
    const { handlers } = createSubscriptionsHandlers()
    server.use(...handlers)
    renderSubscriptions()

    await screen.findByText('alice@example.com')
    const headers = screen.getAllByRole('columnheader').map((header) => header.textContent)
    const renewalOf = (email: string) => {
      const row = screen.getByText(email).closest('tr') as HTMLElement
      return within(row).getAllByRole('cell')[headers.indexOf('Renewal')]?.textContent
    }
    expect(renewalOf('alice@example.com')).toBe('Renews')
    expect(renewalOf('bob@example.com')).toBe('Ends')
  })

  it('claims a renewal only for a paid plan that is billed again', async () => {
    const plans = ['free', 'plus_monthly', 'pro_yearly', null]
    // Every value the backend stores (models/subscription.py SubscriptionStatus).
    const statuses = ['active', 'trial', 'past_due', 'cancelled', 'refunded']
    const rows = plans.flatMap((plan) =>
      statuses.flatMap((status) =>
        // null: the store has not said whether it renews.
        [true, false, null].flatMap((cancels) =>
          ['sub_stripe', null].map((stripeId) => {
            const renews =
              plan !== null &&
              plan !== 'free' &&
              (status === 'active' ||
                status === 'past_due' ||
                // A promo or referral trial has no subscription to charge.
                (status === 'trial' && stripeId !== null))
            return {
              item: {
                id: `${plan}-${status}-${cancels}-${stripeId}`,
                user_id: `${plan}-${status}-${cancels}-${stripeId}`,
                user: {},
                plan_type: plan,
                status,
                cancel_at_period_end: cancels,
                stripe_subscription_id: stripeId,
              },
              shown: cancels ? 'Ends' : renews && cancels === false ? 'Renews' : '—',
            }
          }),
        ),
      ),
    )
    server.use(
      http.get('*/api/v1/admin/subscriptions', () =>
        HttpResponse.json({
          items: rows.map((row) => row.item),
          total: rows.length,
          page: 1,
          page_size: rows.length,
        }),
      ),
    )
    renderSubscriptions()

    const lines = (await screen.findAllByText('Refund')).map((action) => action.closest('tr'))
    const column = screen
      .getAllByRole('columnheader')
      .findIndex((header) => header.textContent === 'Renewal')
    expect(lines.map((line) => line?.cells[column]?.textContent)).toEqual(
      rows.map((row) => row.shown),
    )
  })

  it('filters by the statuses the backend stores', async () => {
    const { handlers, state } = createSubscriptionsHandlers()
    server.use(...handlers)
    renderSubscriptions()
    await screen.findByText('alice@example.com')
    const user = userEvent.setup()
    await user.click(screen.getByRole('combobox', { name: 'Status' }))

    const options = (await screen.findAllByRole('option')).map((option) => option.textContent)
    expect(options).toEqual([
      'All statuses',
      'Active',
      'Trial',
      'Past due',
      'Cancelled',
      'Refunded',
    ])
    await user.click(screen.getByRole('option', { name: 'Trial' }))
    await waitFor(() => {
      expect(state.requests.at(-1)?.searchParams.get('status')).toBe('trial')
    })
  })

  it('refund flow: confirm dialog and success toast show the amount converted from cents', async () => {
    const { handlers, state } = createSubscriptionsHandlers()
    server.use(...handlers)
    renderSubscriptions()

    await screen.findByText('alice@example.com')
    const user = userEvent.setup()
    // First row (alice, $19.99) — multiple rows expose a Refund action.
    const refundButtons = screen.getAllByRole('button', { name: 'Refund' })
    await user.click(refundButtons[0] as HTMLElement)

    const dialog = await screen.findByRole('dialog')
    // Dialog description + confirm label both render major units ($19.99).
    expect(
      within(dialog).getByText(
        'Refund $19.99 for alice@example.com. This is an irreversible full refund of the latest Stripe charge.',
      ),
    ).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Refund $19.99' }))

    await waitFor(() => {
      expect(state.lastRefundUserId).toBe('user_1')
    })
    // The refund response amount is Stripe cents (1999) — the toast must
    // divide by 100 and show $19.99, not $1,999.00.
    expect(
      await screen.findByText('Refund re_123 issued ($19.99, succeeded).'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it.each([
    ['JPY', 1999, '¥1,999'],
    ['INR', 199900, '₹1,999.00'],
    ['KWD', 1999, 'KWD 1.999'],
  ])('refund toast uses the minor unit of %s', async (currency, amount, shown) => {
    const { handlers } = createSubscriptionsHandlers()
    server.use(
      http.post('*/api/v1/admin/subscriptions/user/:userId/refund', () =>
        HttpResponse.json({ refund_id: 're_1', amount, currency, status: 'succeeded' }),
      ),
      ...handlers,
    )
    renderSubscriptions()

    await screen.findByText('alice@example.com')
    const user = userEvent.setup()
    await user.click(screen.getAllByRole('button', { name: 'Refund' })[0] as HTMLElement)
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Refund $19.99' }))

    // Intl puts a no-break space after a currency code; the matcher collapses it.
    expect(
      await screen.findByText(`Refund re_1 issued (${shown}, succeeded).`),
    ).toBeInTheDocument()
  })

  it('hides refund actions for roles without subscriptions.refund', async () => {
    authedAs(['subscriptions.read'])
    const { handlers } = createSubscriptionsHandlers()
    server.use(...handlers)
    renderSubscriptions()

    await screen.findByText('alice@example.com')
    expect(screen.queryByRole('button', { name: 'Refund' })).not.toBeInTheDocument()
  })

  it('exports the current page as CSV via shared/lib/csv', async () => {
    const downloadSpy = vi.spyOn(csv, 'downloadCsv').mockImplementation(() => undefined)
    const { handlers } = createSubscriptionsHandlers()
    server.use(...handlers)
    renderSubscriptions()

    await screen.findByText('alice@example.com')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Export CSV' }))
    await waitFor(() => {
      expect(downloadSpy).toHaveBeenCalledTimes(1)
    })
    const [filename, content] = downloadSpy.mock.calls[0] as [string, string]
    expect(filename).toBe('subscriptions.csv')
    expect(content).toContain('alice@example.com')
    expect(content).toContain('pro_monthly')

    // The file keeps the yes/no question as its header, so true means "ends".
    const [header, ...lines] = content.split(/\r?\n/).map((line) => line.split(','))
    const cancels = header?.findIndex((cell) => cell.includes('Cancels at period end')) ?? -1
    const cellOf = (email: string) =>
      lines.find((line) => line.some((cell) => cell.includes(email)))?.[cancels]
    expect(cellOf('alice@example.com')).toContain('false')
    expect(cellOf('bob@example.com')).toContain('true')
  })

  it('filters provider SERVER-side via the billing_provider query param', async () => {
    const { handlers, state } = createSubscriptionsHandlers()
    server.use(...handlers)
    renderSubscriptions('/subscriptions?provider=apple')

    // The handler applies the billing_provider filter: only the apple row.
    expect(await screen.findByText('carol@example.com')).toBeInTheDocument()
    expect(screen.queryByText('alice@example.com')).not.toBeInTheDocument()
    expect(screen.queryByText('dave@example.com')).not.toBeInTheDocument()
    expect(
      state.requests.some((url) => url.searchParams.get('billing_provider') === 'apple'),
    ).toBe(true)
  })

  it('shows Refund for Stripe rows and View transaction for store rows (A8-05)', async () => {
    const { handlers } = createSubscriptionsHandlers()
    server.use(...handlers)
    renderSubscriptions()

    await screen.findByText('alice@example.com')
    // alice + bob are stripe; carol + dave are apple/google.
    expect(screen.getAllByRole('button', { name: 'Refund' })).toHaveLength(2)
    expect(screen.getAllByRole('button', { name: 'View transaction' })).toHaveLength(2)
  })

  it('store row dialog shows receipt fields and marks refunded with iap.write', async () => {
    const marked: string[] = []
    server.use(
      http.post('*/api/v1/admin/iap/transactions/:txnId/mark-refunded', ({ params }) => {
        marked.push(String(params.txnId))
        return HttpResponse.json({ subscription_id: 'sub_3', status: 'refunded' })
      }),
    )
    const { handlers, state } = createSubscriptionsHandlers()
    server.use(...handlers)
    renderSubscriptions()

    await screen.findByText('carol@example.com')
    const user = userEvent.setup()
    // First View transaction button = carol (apple row).
    await user.click(screen.getAllByRole('button', { name: 'View transaction' })[0] as HTMLElement)

    // The dialog fetched the per-user subscription detail endpoint.
    const detail = await screen.findByRole('dialog')
    await waitFor(() => {
      expect(
        state.requests.some((url) => url.pathname.endsWith('/api/v1/admin/subscriptions/user/user_3')),
      ).toBe(true)
    })
    expect(within(detail).getByText('Apple original transaction ID: 1000000000000001')).toBeInTheDocument()
    expect(within(detail).getByText('Apple App Store')).toBeInTheDocument()

    await user.click(within(detail).getByRole('button', { name: 'Mark refunded' }))

    // Confirm dialog stacks on top (Radix aria-hides the one below, so find
    // it by its description text rather than by counting dialogs).
    const confirmDescription = await screen.findByText(/as refunded\. This only updates/)
    const confirmDialog = confirmDescription.closest('[role="dialog"]') as HTMLElement
    expect(confirmDialog).not.toBeNull()
    await user.click(within(confirmDialog).getByRole('button', { name: 'Mark refunded' }))

    await waitFor(() => {
      expect(marked).toEqual(['1000000000000001'])
    })
    expect(
      await screen.findByText('Transaction 1000000000000001 marked refunded.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('hides Mark refunded without iap.write (A8-01)', async () => {
    authedAs(['subscriptions.read', 'iap.read', 'subscriptions.refund'])
    const { handlers } = createSubscriptionsHandlers()
    server.use(...handlers)
    renderSubscriptions()

    await screen.findByText('carol@example.com')
    const user = userEvent.setup()
    await user.click(screen.getAllByRole('button', { name: 'View transaction' })[0] as HTMLElement)

    const detail = await screen.findByRole('dialog')
    expect(within(detail).getByText('Apple original transaction ID: 1000000000000001')).toBeInTheDocument()
    expect(within(detail).queryByRole('button', { name: 'Mark refunded' })).not.toBeInTheDocument()
  })
})
