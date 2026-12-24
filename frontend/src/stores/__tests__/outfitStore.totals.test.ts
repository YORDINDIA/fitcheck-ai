/** `totalOutfits` (the Dashboard card) follows every create and delete, without a refetch. */
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/api/outfits', () => ({
  createOutfit: vi.fn(),
  duplicateOutfit: vi.fn(),
  deleteOutfit: vi.fn(),
  batchDeleteOutfits: vi.fn(),
  getOutfit: vi.fn().mockRejectedValue(new Error('not used')),
  getAvailableItems: vi.fn().mockRejectedValue(new Error('not used')),
}))

import * as outfitsApi from '@/api/outfits'
import { createOutfitFromSavedItems } from '@/lib/outfit-from-upload'
import { useOutfitStore } from '@/stores/outfitStore'
import type { Outfit } from '@/types'

const outfit = (id: string) => ({ id, name: id, item_ids: [], images: [], tags: [] }) as unknown as Outfit
const ids = () => useOutfitStore.getState().outfits.map((o) => o.id)

beforeEach(() => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  useOutfitStore.getState().reset()
  // Two loaded rows out of 30 on the server.
  useOutfitStore.setState({ outfits: [outfit('a'), outfit('b')], totalOutfits: 30 })
})

describe('outfit totals', () => {
  it('counts a duplicate, a saved draft and an uploaded look', async () => {
    vi.mocked(outfitsApi.duplicateOutfit).mockResolvedValue(outfit('copy'))
    await useOutfitStore.getState().duplicateOutfit('a')
    expect(useOutfitStore.getState().totalOutfits).toBe(31)

    vi.mocked(outfitsApi.createOutfit).mockResolvedValueOnce(outfit('draft'))
    useOutfitStore.setState({ creationItems: new Set(['i']), creationName: 'Draft' })
    await useOutfitStore.getState().saveOutfitFromDraft()
    expect(useOutfitStore.getState().totalOutfits).toBe(32)

    vi.mocked(outfitsApi.createOutfit).mockResolvedValueOnce(outfit('upload'))
    await createOutfitFromSavedItems([{ id: 'i', category: 'tops' }])
    expect(useOutfitStore.getState().totalOutfits).toBe(33)
    expect(ids()).toEqual(['upload', 'draft', 'copy', 'a', 'b'])
  })

  it('counts a delete', async () => {
    await useOutfitStore.getState().deleteOutfit('a')
    expect(useOutfitStore.getState().totalOutfits).toBe(29)
    expect(ids()).toEqual(['b'])
  })

  it('counts a bulk delete and closes a deleted open outfit', async () => {
    useOutfitStore.setState({ selectedOutfits: new Set(['a', 'b']), selectedOutfit: outfit('b') })
    await useOutfitStore.getState().deleteSelectedOutfits()
    expect(useOutfitStore.getState()).toMatchObject({ totalOutfits: 28, outfits: [], selectedOutfit: null })
    expect(useOutfitStore.getState().selectedOutfits.size).toBe(0)
  })
})
