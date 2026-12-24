/** On a phone the create page is the closet first; the look opens from a bar. */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/api/outfits', () => ({ getAvailableItems: vi.fn(), createOutfit: vi.fn() }))

import { createOutfit, getAvailableItems } from '@/api/outfits'
import OutfitCreatePage from '@/pages/outfits/OutfitCreatePage'
import { useOutfitStore } from '@/stores/outfitStore'

const items = [
  { id: 'item-1', name: 'Cream sweater', category: 'tops', colors: ['cream'], image_url: 'https://x.test/a.jpg' },
  { id: 'item-2', name: 'Blue jeans', category: 'bottoms', colors: ['blue'], image_url: 'https://x.test/b.jpg' },
]

// jsdom has no matchMedia, which every media-query hook reads as a phone.
type Entry = string | { pathname: string; search: string; state: object }
function open(...entries: Entry[]) {
  const router = createMemoryRouter(
    [
      { path: '/outfits', element: <p>All outfits</p> },
      { path: '/outfits/new', element: <OutfitCreatePage /> },
      { path: '/outfits/:id', element: <p>Saved outfit</p> },
    ],
    { initialEntries: ['/outfits', ...entries], initialIndex: entries.length }
  )
  // As in main.tsx: development runs every arrival effect twice.
  render(
    <StrictMode>
      <RouterProvider router={router} />
    </StrictMode>
  )
  return router
}

/** The server's answer: the whole closet, or the part of `ids` that is in it. */
const closet = (rows: typeof items, unlisted: typeof items = []) =>
  vi.mocked(getAvailableItems).mockImplementation(async (ids) =>
    ids ? [...rows, ...unlisted].filter((item) => ids.includes(item.id)) : rows
  )

describe('OutfitCreatePage on a phone', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useOutfitStore.getState().resetOutfitDraft()
    closet(items)
  })

  it('shows only the closet until a piece is picked', async () => {
    open('/outfits/new')
    expect(await screen.findByRole('button', { name: 'Cream sweater' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Outfit name')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /generate preview/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Continue' })).not.toBeInTheDocument()
  })

  it('opens every field and action from the bar, and back returns to the same picks', async () => {
    const user = userEvent.setup()
    const router = open('/outfits/new')
    await user.click(await screen.findByRole('button', { name: 'Cream sweater' }))
    await user.click(screen.getByRole('button', { name: 'Blue jeans' }))
    await user.click(screen.getByRole('button', { name: 'Remove Blue jeans from this outfit' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    const sheet = await screen.findByRole('dialog', { name: 'Outfit preview' })
    // Not the name field: focusing it would raise the keyboard over the preview.
    expect(sheet).toHaveFocus()
    for (const label of ['Outfit name', 'Style', 'Season', 'Occasion', 'Tags, comma separated']) {
      expect(within(sheet).getByLabelText(label)).toBeInTheDocument()
    }
    for (const name of [/generate preview/i, /save without a preview/i, /add a note/i]) {
      expect(within(sheet).getByRole('button', { name })).toBeInTheDocument()
    }

    await router.navigate(-1)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(router.state.location.pathname).toBe('/outfits/new')
    expect(screen.getByRole('button', { name: 'Cream sweater' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('does not reopen the sheet over the first pick after a reload', async () => {
    const user = userEvent.setup()
    const router = open('/outfits/new?step=look')
    await user.click(await screen.findByRole('button', { name: 'Cream sweater' }))
    expect(router.state.location.search).toBe('')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it.each([
    ['the close button', () => userEvent.click(screen.getByRole('button', { name: 'Close' }))],
    ['Escape', () => userEvent.keyboard('{Escape}')],
  ])('leaves no dead Back press after closing with %s, and returns the focus', async (_how, close) => {
    const user = userEvent.setup()
    const router = open('/outfits/new')
    await user.click(await screen.findByRole('button', { name: 'Cream sweater' }))
    for (let i = 0; i < 2; i++) {
      await user.click(screen.getByRole('button', { name: 'Continue' }))
      await screen.findByRole('dialog')
      await close()
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      await waitFor(() => expect(screen.getByRole('button', { name: 'Continue' })).toHaveFocus())
    }
    expect(screen.getByRole('button', { name: 'Cream sweater' })).toHaveAttribute('aria-pressed', 'true')
    await act(() => router.navigate(-1))
    expect(router.state.location.pathname).toBe('/outfits')
  })

  it.each([
    ['the close button', () => fireEvent.click(screen.getByRole('button', { name: 'Close' }))],
    ['Escape', () => fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })],
  ])('keeps the draft when %s is pressed twice at once', async (_how, close) => {
    const user = userEvent.setup()
    const router = open('/outfits/new')
    await user.click(await screen.findByRole('button', { name: 'Cream sweater' }))
    // Again after Forward: the first close must not block the next one.
    for (const reopen of [() => user.click(screen.getByRole('button', { name: 'Continue' })), () => router.navigate(1)]) {
      await act(async () => void (await reopen()))
      await screen.findByRole('dialog')
      act(() => {
        close()
        close()
      })
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      expect(router.state.location.pathname).toBe('/outfits/new')
      expect(screen.getByRole('button', { name: 'Cream sweater' })).toHaveAttribute('aria-pressed', 'true')
    }
  })

  it('catches the second tap on the close button before it reaches the page below', async () => {
    const user = userEvent.setup()
    open('/outfits/new')
    await user.click(await screen.findByRole('button', { name: 'Cream sweater' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByRole('dialog')
    await waitFor(() => expect(screen.queryByTestId('tap-shield')).not.toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.getByTestId('tap-shield')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByTestId('tap-shield')).not.toBeInTheDocument())
  })

  it('opens the look once when Continue is pressed twice at once', async () => {
    const user = userEvent.setup()
    open('/outfits/new')
    await user.click(await screen.findByRole('button', { name: 'Cream sweater' }))
    // Again after Back: the first Continue must not block the next one.
    for (let i = 0; i < 2; i++) {
      const button = screen.getByRole('button', { name: 'Continue' })
      act(() => {
        fireEvent.click(button)
        fireEvent.click(button)
      })
      await screen.findByRole('dialog')
      await user.click(screen.getByRole('button', { name: 'Close' }))
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    }
  })

  it('leaves no dead Back press after a reload on the look step', async () => {
    const router = open('/outfits/new', { pathname: '/outfits/new', search: '?step=look', state: { closetBelow: true } })
    await screen.findByRole('button', { name: 'Cream sweater' })
    await waitFor(() => expect(router.state.location.search).toBe(''))
    await act(() => router.navigate(-1))
    expect(router.state.location.pathname).toBe('/outfits')
  })

  it('offers no empty sheet when Forward leads back to a look without pieces', async () => {
    const user = userEvent.setup()
    const router = open('/outfits/new')
    await user.click(await screen.findByRole('button', { name: 'Cream sweater' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByRole('dialog')
    await act(() => router.navigate(-1))
    await user.click(await screen.findByRole('button', { name: 'Remove Cream sweater from this outfit' }))
    await act(() => router.navigate(1))
    expect(router.state.location.search).toBe('?step=look')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('lets the person save again after a save that failed', async () => {
    const user = userEvent.setup()
    vi.mocked(createOutfit).mockRejectedValue(new Error('offline'))
    open('/outfits/new')
    await user.click(await screen.findByRole('button', { name: 'Cream sweater' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(await screen.findByLabelText('Outfit name'), 'Sunday')
    const save = screen.getByRole('button', { name: /save without a preview/i })
    await user.click(save)
    await waitFor(() => expect(createOutfit).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(save).toBeEnabled())
  })

  it.each([false, true])('goes back to the list after saving (Back pressed meanwhile: %s)', async (backFirst) => {
    const user = userEvent.setup()
    let answer!: () => void
    vi.mocked(createOutfit).mockReturnValue(
      new Promise((resolve) => {
        answer = () => resolve({ id: 'o1', item_ids: ['item-1'], images: [], tags: [] } as never)
      })
    )
    const router = open('/outfits/new')
    await user.click(await screen.findByRole('button', { name: 'Cream sweater' }))
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(await screen.findByLabelText('Outfit name'), 'Sunday')
    await user.click(screen.getByRole('button', { name: /save without a preview/i }))
    if (backFirst) await act(() => router.navigate(-1))
    answer()

    expect(await screen.findByText('Saved outfit')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/outfits/o1')
    await act(() => router.navigate(-1))
    expect(router.state.location.pathname).toBe('/outfits')
  })

  it('offers no look for pieces that are deleted', async () => {
    open('/outfits/new?items=gone')
    await screen.findByRole('button', { name: 'Cream sweater' })
    await waitFor(() => expect(useOutfitStore.getState().creationItems.size).toBe(0))
    expect(screen.queryByRole('button', { name: 'Continue' })).not.toBeInTheDocument()
  })

  it('keeps a piece that the picker list left out, and drops the deleted one beside it', async () => {
    closet(items, [{ ...items[0], id: 'item-501', name: 'Old coat' }])
    open('/outfits/new?items=item-501,gone')
    expect(await screen.findByRole('button', { name: 'Remove Old coat from this outfit' })).toBeInTheDocument()
    expect([...useOutfitStore.getState().creationItems]).toEqual(['item-501'])
  })
  /** The closet loads; the piece `?items=` names is looked up separately. */
  const lookup = (answer: () => Promise<typeof items>) =>
    vi.mocked(getAvailableItems).mockImplementation(async (ids) => (ids ? answer() : items))

  it('shows an error with Retry, and saves nothing, while a chosen piece cannot be looked up', async () => {
    const user = userEvent.setup()
    lookup(() => Promise.reject(new Error('offline')))
    open('/outfits/new?items=item-1,item-501')
    const retry = await screen.findByRole('button', { name: /retry|try again/i })
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(await screen.findByLabelText('Outfit name'), 'Sunday')
    expect(screen.getByRole('button', { name: /save without a preview/i })).toBeDisabled()
    expect(screen.getByRole('button', { name: /generate preview/i })).toBeDisabled()
    await user.keyboard('{Escape}')

    lookup(async () => [{ ...items[0], id: 'item-501', name: 'Old coat' }])
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(retry)
    expect(await screen.findByRole('button', { name: 'Remove Old coat from this outfit' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(await screen.findByRole('button', { name: /save without a preview/i })).toBeEnabled()
  })

  it.each([false, true])('keeps a pick made while the chosen piece is looked up (lookup fails: %s)', async (isError) => {
    const user = userEvent.setup()
    const answers: Array<(rows: typeof items) => void> = []
    let fail!: () => void
    lookup(
      () =>
        new Promise((resolve, reject) => {
          fail ??= () => reject(new Error('offline'))
          answers.push(resolve)
        })
    )
    open('/outfits/new?items=gone')
    await user.click(await screen.findByRole('button', { name: 'Blue jeans' }))
    await waitFor(() => expect(answers).toHaveLength(2))
    await act(async () => answers[1]([]))
    // The older answer, or its failure, says nothing about the newer choice.
    await act(async () => (isError ? fail() : answers[0]([])))
    expect([...useOutfitStore.getState().creationItems]).toEqual(['item-2'])
    expect(screen.queryByRole('button', { name: /retry|try again/i })).not.toBeInTheDocument()
  })

  it('looks nothing up while the closet itself has not loaded', async () => {
    vi.mocked(getAvailableItems).mockRejectedValue(new Error('offline'))
    open('/outfits/new?items=item-1')
    await screen.findByRole('button', { name: /retry|try again/i })
    expect(getAvailableItems).not.toHaveBeenCalledWith(expect.anything())
  })
})
