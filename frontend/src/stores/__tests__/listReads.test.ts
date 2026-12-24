/** A read that started before a save must not bring the old rows back. */
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/api/items', () => ({ getItems: vi.fn(), getItem: vi.fn(), updateItem: vi.fn(), deleteItem: vi.fn() }))
vi.mock('@/api/outfits', () => ({
  getOutfits: vi.fn(), getOutfit: vi.fn(), toggleOutfitFavorite: vi.fn(), deleteOutfit: vi.fn(),
}))

import * as itemsApi from '@/api/items'
import * as outfitsApi from '@/api/outfits'
import { clearRequestCache } from '@/lib/requestCache'
import { useOutfitStore } from '../outfitStore'
import { useClosetStore } from '../wardrobeStore'

type Row = { id: string; name: string; is_favorite: boolean }
let server: Row[]
let pending: Array<() => void>
/** Answers with the server's rows as they were when the request was sent. */
const read = (pick: () => unknown) => () => {
  const answer = pick()
  return new Promise((resolve) => pending.push(() => resolve(answer))) as never
}
const page = (key: string) => (f: { page?: number } = {}) => {
  const start = ((f.page ?? 1) - 1) * 2
  const rows = server.slice(start, start + 2).map((r) => ({ ...r, colors: [], tags: [], created_at: '2026-06-01' }))
  return read(() => ({ [key]: rows, total: server.length, has_next: start + 2 < server.length }))()
}
const settle = async () => {
  for (let i = 0; i < 4; i++) {
    pending.splice(0).forEach((answer) => answer())
    await new Promise((resolve) => setTimeout(resolve, 0))
  }
}

const closet = {
  rows: () => useClosetStore.getState().items as unknown as Row[],
  load: () => useClosetStore.getState().fetchItems(true),
  more: () => useClosetStore.getState().fetchMore(),
  open: (id: string) => useClosetStore.getState().fetchItemById(id),
  remove: (id: string) => useClosetStore.getState().deleteItem(id),
  edit: (id: string) => useClosetStore.getState().updateItem(id, { is_favorite: true } as never),
  busy: () => useClosetStore.getState().isLoading || useClosetStore.getState().isLoadingMore,
}
const outfits: typeof closet = {
  rows: () => useOutfitStore.getState().outfits as unknown as Row[],
  load: () => useOutfitStore.getState().fetchOutfits(true),
  more: () => useOutfitStore.getState().fetchMore(),
  open: (id) => useOutfitStore.getState().fetchOutfitById(id),
  remove: (id) => useOutfitStore.getState().deleteOutfit(id),
  edit: (id) => useOutfitStore.getState().toggleOutfitFavorite(id) as never,
  busy: () => useOutfitStore.getState().isLoading || useOutfitStore.getState().isLoadingMore,
}

beforeEach(async () => {
  server = ['a', 'b', 'c'].map((id) => ({ id, name: id, is_favorite: false }))
  pending = []
  const one = (id: string) => read(() => ({ ...server.find((r) => r.id === id), colors: [], tags: [] }))()
  const remove = async (id: string) => void (server = server.filter((r) => r.id !== id))
  const edit = async (id: string) => {
    server = server.map((r) => (r.id === id ? { ...r, is_favorite: true } : r))
    return { ...server.find((r) => r.id === id), colors: [], tags: [] } as never
  }
  vi.mocked(itemsApi.getItems).mockImplementation(page('items') as never)
  vi.mocked(outfitsApi.getOutfits).mockImplementation(page('outfits') as never)
  vi.mocked(itemsApi.getItem).mockImplementation(one)
  vi.mocked(outfitsApi.getOutfit).mockImplementation(one)
  vi.mocked(itemsApi.deleteItem).mockImplementation(remove as never)
  vi.mocked(outfitsApi.deleteOutfit).mockImplementation(remove as never)
  vi.mocked(itemsApi.updateItem).mockImplementation(edit)
  vi.mocked(outfitsApi.toggleOutfitFavorite).mockImplementation(edit)
  clearRequestCache()
  useClosetStore.getState().reset()
  useOutfitStore.getState().reset()
})

describe.each([['closet', closet], ['outfits', outfits]])('%s', (_name, list) => {
  beforeEach(async () => {
    void list.load()
    await settle()
    expect(list.rows().map((r) => r.id)).toEqual(['a', 'b'])
  })

  it('a refresh that overlaps a delete does not show the deleted row', async () => {
    void list.load()
    await list.remove('a')
    await settle()
    expect(list.rows().map((r) => r.id)).toEqual(['b', 'c'])
    expect(list.busy()).toBe(false)
  })

  it('a next page that overlaps an edit shows the edit', async () => {
    void list.more()
    await list.edit('c')
    await settle()
    expect(list.rows().find((r) => r.id === 'c')?.is_favorite).toBe(true)
    expect(list.busy()).toBe(false)
  })

  it('a detail read that overlaps an edit shows the edit', async () => {
    void list.open('a')
    await list.edit('a')
    await settle()
    expect(list.rows().find((r) => r.id === 'a')?.is_favorite).toBe(true)
  })
})
