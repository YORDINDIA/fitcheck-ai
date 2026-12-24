import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as fc from 'fast-check'

const mocks = vi.hoisted(() => ({
  getItems: vi.fn(),
  getItem: vi.fn(),
  updateItem: vi.fn(),
  deleteItem: vi.fn(),
  batchDeleteItems: vi.fn(),
  toggleItemFavorite: vi.fn(),
  markItemAsWorn: vi.fn(),
}))

vi.mock('@/api/items', () => ({
  getItems: mocks.getItems,
  getItem: mocks.getItem,
  updateItem: mocks.updateItem,
  deleteItem: mocks.deleteItem,
  batchDeleteItems: mocks.batchDeleteItems,
  toggleItemFavorite: mocks.toggleItemFavorite,
  markItemAsWorn: mocks.markItemAsWorn,
}))

import { useClosetStore } from '../wardrobeStore'
import { clearRequestCache } from '@/lib/requestCache'
import type { Item } from '@/types'

const item = (overrides: Partial<Item> = {}): Item =>
  ({
    id: 'item-1',
    name: 'Linen shirt',
    category: 'tops',
    brand: 'Uniqlo',
    colors: ['white'],
    occasion_tags: ['informal'],
    tags: ['summer'],
    condition: 'clean',
    is_favorite: false,
    usage_times_worn: 4,
    price: 40,
    created_at: '2026-06-01T00:00:00.000Z',
    updated_at: '2026-06-01T00:00:00.000Z',
    images: [],
    ...overrides,
  }) as unknown as Item

function paginated(items: Item[], total = items.length) {
  return {
    items,
    total,
    page: 1,
    total_pages: 1,
    has_prev: false,
    has_next: false,
  }
}

describe('wardrobe store', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    // Reset the shared request cache so tests do not leak cached lists
    // between each other (the store's cache keys are user-scoped to 'anon'
    // in the test environment).
    clearRequestCache()
    // Full reset so `hasLoaded` does not leak across tests.
    useClosetStore.setState({
      items: [],
      filteredItems: [],
      selectedItem: null,
      selectedItems: new Set(),
      filters: {
        category: 'all',
        color: '',
        occasion: '',
        condition: 'all',
        search: '',
        isFavorite: false,
      },
      isLoading: false,
      hasLoaded: false,
      isLoadingMore: false,
      isDetailLoading: false,
      error: null,
      page: 1,
      pageSize: 24,
      totalItems: 0,
      hasMore: true,
    })
  })

  it('exposes hasLoaded so consumers can tell "not yet loaded" from "genuinely empty"', async () => {
    expect(useClosetStore.getState().hasLoaded).toBe(false)

    mocks.getItems.mockResolvedValue(paginated([]))
    await useClosetStore.getState().fetchItems(true)

    expect(useClosetStore.getState().hasLoaded).toBe(true)
    expect(useClosetStore.getState().items).toEqual([])
  })

  it('fetchMore appends the next page and keeps hasLoaded true', async () => {
    // First page advertises a next page so fetchMore has somewhere to go.
    mocks.getItems.mockResolvedValueOnce({
      items: [item()],
      total: 2,
      page: 1,
      total_pages: 2,
      has_prev: false,
      has_next: true,
    })
    await useClosetStore.getState().fetchItems(true)

    mocks.getItems.mockResolvedValueOnce({
      items: [item({ id: 'item-2', name: 'Jeans' })],
      total: 2,
      page: 2,
      total_pages: 2,
      has_prev: true,
      has_next: false,
    })
    await useClosetStore.getState().fetchMore()

    expect(useClosetStore.getState().items).toHaveLength(2)
    expect(useClosetStore.getState().hasLoaded).toBe(true)
    expect(mocks.getItems).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 2, page_size: 24 })
    )
  })

  it('clears the open detail selection when that item is bulk-deleted', async () => {
    const open = item()
    const other = item({ id: 'item-2', name: 'Jeans' })
    mocks.getItems.mockResolvedValue(paginated([open, other]))
    await useClosetStore.getState().fetchItems(true)
    useClosetStore.getState().setSelectedItem(open)
    useClosetStore.getState().toggleItemSelected(open.id)

    mocks.batchDeleteItems.mockResolvedValue({ deleted_count: 1 })
    await useClosetStore.getState().deleteSelectedItems()

    expect(useClosetStore.getState().selectedItem).toBeNull()
    expect(useClosetStore.getState().selectedItems.size).toBe(0)
  })

  it('shows every item again after a color filter is cleared', async () => {
    mocks.getItems.mockResolvedValue(paginated([item()]))
    useClosetStore.getState().setFilter('color', 'white')
    useClosetStore.getState().setFilter('color', '')
    await useClosetStore.getState().fetchItems()
    expect(useClosetStore.getState().filteredItems).toHaveLength(1)
  })

  it('property: after the closet page closes, the next page always gets the whole closet', async () => {
    const closet = [item(), item({ id: 'shoes', category: 'shoes' }), item({ id: 'fav', is_favorite: true })]
    const wait: Array<() => void> = []
    mocks.getItems.mockImplementation((f: { category?: string; is_favorite?: boolean }) => {
      const rows = closet.filter(
        (i) => (!f.category || i.category === f.category) && (!f.is_favorite || i.is_favorite),
      )
      return new Promise((resolve) => wait.push(() => resolve(paginated(rows))))
    })
    mocks.getItem.mockImplementation(
      (id: string) => new Promise((resolve) => wait.push(() => resolve(closet.find((i) => i.id === id)))),
    )
    const step = fc.constantFrom('shoes', 'favorites', 'reset', 'fetch', 'detail', 'settle')
    const settleAll = async () => {
      wait.splice(0).forEach((settle) => settle())
      await new Promise((resolve) => setTimeout(resolve, 0))
    }
    await fc.assert(
      fc.asyncProperty(fc.array(step, { maxLength: 10 }), fc.boolean(), async (steps, settleFirst) => {
        clearRequestCache()
        wait.length = 0
        const store = useClosetStore.getState()
        store.reset()
        for (const name of steps) {
          if (name === 'shoes') store.setFilter('category', 'shoes')
          else if (name === 'favorites') store.setFilter('isFavorite', true)
          else if (name === 'reset') store.resetFilters()
          else if (name === 'fetch') void store.fetchItems(true)
          else if (name === 'detail') void store.fetchItemById('fav')
          else {
            wait.shift()?.()
            await new Promise((resolve) => setTimeout(resolve, 0))
          }
        }
        store.leaveClosetPage()
        // The other page may open before or after the pending answers arrive.
        if (settleFirst) await settleAll()
        // Outfits and Recommendations load only when the list is empty.
        if (useClosetStore.getState().items.length === 0) void store.fetchItems()
        await settleAll()

        expect(useClosetStore.getState().items).toHaveLength(3)
        expect(useClosetStore.getState()).toMatchObject({ totalItems: 3, isLoading: false })
      }),
      { numRuns: 100 },
    )
  })

  describe('leaving the closet page', () => {
    const whole = [item(), item({ id: 'fav', is_favorite: true })]
    let answer!: (value: unknown) => void
    const pending = () => new Promise((resolve) => (answer = resolve))
    const settled = () => new Promise((resolve) => setTimeout(resolve, 0))
    const store = () => useClosetStore.getState()

    it('drops a filtered list that is still on its way', async () => {
      mocks.getItems.mockReturnValue(pending())
      store().setFilter('isFavorite', true)
      void store().fetchItems()
      store().resetFilters()
      store().leaveClosetPage()
      answer(paginated([whole[1]]))
      await settled()
      expect(store()).toMatchObject({ items: [], hasLoaded: false, isLoading: false })
    })

    it('drops a filtered list whose filter was cleared but not fetched again', async () => {
      mocks.getItems.mockResolvedValueOnce(paginated(whole))
      await store().fetchItems()
      mocks.getItems.mockResolvedValueOnce(paginated([whole[1]]))
      store().setFilter('isFavorite', true)
      await store().fetchItems()
      store().resetFilters()
      store().leaveClosetPage()
      expect(store()).toMatchObject({ items: [], hasLoaded: false })
    })

    it('does not let a late item detail pass for the whole closet', async () => {
      mocks.getItems.mockResolvedValueOnce(paginated([whole[1]]))
      store().setFilter('isFavorite', true)
      await store().fetchItems()
      mocks.getItem.mockReturnValue(pending())
      void store().fetchItemById('fav')
      store().leaveClosetPage()
      answer(whole[1])
      await settled()
      expect(store().items).toEqual([])
      expect(store().selectedItem?.id).toBe('fav')
    })
  })

  it('keeps the new wear count when the list is read again within the freshness window', async () => {
    mocks.getItems.mockResolvedValueOnce(paginated([item({ usage_times_worn: 4 })]))
    await useClosetStore.getState().fetchItems()
    mocks.markItemAsWorn.mockResolvedValue({ id: 'item-1', usage_times_worn: 5 })
    await useClosetStore.getState().markItemAsWorn('item-1')

    mocks.getItems.mockResolvedValueOnce(paginated([item({ usage_times_worn: 5 })]))
    await useClosetStore.getState().fetchItems()

    expect(useClosetStore.getState().items[0].usage_times_worn).toBe(5)
  })

  it('bulk delete keeps items that a refresh loaded while it was running', async () => {
    let finishDelete!: () => void
    mocks.batchDeleteItems.mockReturnValue(new Promise<void>((resolve) => (finishDelete = resolve)))
    useClosetStore.setState({ items: [item()], totalItems: 1, selectedItems: new Set(['item-1']) })
    const deleting = useClosetStore.getState().deleteSelectedItems()
    useClosetStore.setState({ items: [item(), item({ id: 'item-2' })], totalItems: 2 })
    finishDelete()
    await deleting

    expect(useClosetStore.getState().items.map((i) => i.id)).toEqual(['item-2'])
    expect(useClosetStore.getState().totalItems).toBe(1)
  })

  it('does not hoist a global error when a deep-linked item 404s', async () => {
    mocks.getItems.mockResolvedValue(paginated([]))
    await useClosetStore.getState().fetchItems(true)
    expect(useClosetStore.getState().error).toBeNull()

    mocks.getItem.mockRejectedValue({
      isAxiosError: true,
      message: 'Request failed with status code 404',
      response: { status: 404, data: { error: 'Not found' } },
    })
    await useClosetStore.getState().fetchItemById('missing')

    expect(useClosetStore.getState().error).toBeNull()
    expect(useClosetStore.getState().isDetailLoading).toBe(false)
  })

  it('coalesces concurrent identical list fetches onto one API call', async () => {
    let resolveFetch: (v: unknown) => void = () => {}
    mocks.getItems.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveFetch = resolve
        })
    )

    const p1 = useClosetStore.getState().fetchItems()
    const p2 = useClosetStore.getState().fetchItems()
    expect(mocks.getItems).toHaveBeenCalledTimes(1)

    resolveFetch(paginated([item()]))
    await Promise.all([p1, p2])

    expect(mocks.getItems).toHaveBeenCalledTimes(1)
    expect(useClosetStore.getState().items).toHaveLength(1)
    expect(useClosetStore.getState().hasLoaded).toBe(true)
  })

  it('reuses a fresh cached list instead of re-fetching on a second load', async () => {
    mocks.getItems.mockResolvedValue(paginated([item()]))
    await useClosetStore.getState().fetchItems()
    await useClosetStore.getState().fetchItems()

    expect(mocks.getItems).toHaveBeenCalledTimes(1)
  })

  it('forces a fresh fetch when refresh=true', async () => {
    mocks.getItems.mockResolvedValue(paginated([item()]))
    await useClosetStore.getState().fetchItems()
    await useClosetStore.getState().fetchItems(true)

    expect(mocks.getItems).toHaveBeenCalledTimes(2)
  })

  it('a delete invalidates the cached list so the next read re-fetches', async () => {
    mocks.getItems.mockResolvedValue(paginated([item()]))
    mocks.deleteItem.mockResolvedValue(undefined)

    await useClosetStore.getState().fetchItems()
    expect(useClosetStore.getState().totalItems).toBe(1)
    await useClosetStore.getState().deleteItem('item-1')
    expect(useClosetStore.getState().totalItems).toBe(0)
    await useClosetStore.getState().fetchItems()

    // Initial load + post-delete re-read (cache was invalidated).
    expect(mocks.getItems).toHaveBeenCalledTimes(2)
  })

  it('a plain fetchItems() replaces the loaded list instead of appending', async () => {
    mocks.getItems.mockResolvedValueOnce(paginated([item()]))
    await useClosetStore.getState().fetchItems(true)
    expect(useClosetStore.getState().items.map((i) => i.id)).toEqual(['item-1'])

    // Simulate a mutation (cache invalidated) so the next plain load goes to
    // the wire with different page-1 content: replacement must not append the
    // old rows.
    clearRequestCache()
    mocks.getItems.mockResolvedValueOnce(paginated([item({ id: 'item-2', name: 'Jeans' })]))
    await useClosetStore.getState().fetchItems()

    expect(useClosetStore.getState().items.map((i) => i.id)).toEqual(['item-2'])
    expect(useClosetStore.getState().page).toBe(1)
  })

  it('a plain fetchItems() after fetchMore resets to page 1 with no duplicates', async () => {
    mocks.getItems.mockResolvedValueOnce({
      items: [item()],
      total: 2,
      page: 1,
      total_pages: 2,
      has_prev: false,
      has_next: true,
    })
    await useClosetStore.getState().fetchItems(true)

    mocks.getItems.mockResolvedValueOnce({
      items: [item({ id: 'item-2', name: 'Jeans' })],
      total: 2,
      page: 2,
      total_pages: 2,
      has_prev: true,
      has_next: false,
    })
    await useClosetStore.getState().fetchMore()
    expect(useClosetStore.getState().items.map((i) => i.id)).toEqual(['item-1', 'item-2'])

    // The forced page-1 result is still cached: the plain fetch replaces with
    // page 1 only, so the page-2 rows cannot duplicate the list.
    await useClosetStore.getState().fetchItems()
    expect(useClosetStore.getState().items.map((i) => i.id)).toEqual(['item-1'])
    expect(useClosetStore.getState().page).toBe(1)
    expect(useClosetStore.getState().hasMore).toBe(true)
  })

  it('refresh=true also replaces instead of appending', async () => {
    mocks.getItems.mockResolvedValueOnce({
      items: [item()],
      total: 2,
      page: 1,
      total_pages: 2,
      has_prev: false,
      has_next: true,
    })
    await useClosetStore.getState().fetchItems(true)

    mocks.getItems.mockResolvedValueOnce({
      items: [item({ id: 'item-2', name: 'Jeans' })],
      total: 2,
      page: 2,
      total_pages: 2,
      has_prev: true,
      has_next: false,
    })
    await useClosetStore.getState().fetchMore()
    expect(useClosetStore.getState().items.map((i) => i.id)).toEqual(['item-1', 'item-2'])

    // Forced re-fetch returns a NEW page 1: must replace, not append.
    mocks.getItems.mockResolvedValueOnce({
      items: [item({ id: 'item-3', name: 'Shirt' })],
      total: 1,
      page: 1,
      total_pages: 1,
      has_prev: false,
      has_next: false,
    })
    await useClosetStore.getState().fetchItems(true)

    expect(useClosetStore.getState().items.map((i) => i.id)).toEqual(['item-3'])
    expect(useClosetStore.getState().page).toBe(1)
  })
})
