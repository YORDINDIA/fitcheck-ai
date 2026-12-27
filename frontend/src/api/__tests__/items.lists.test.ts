/** Old rows hold null where a list belongs; every reader of an item expects a list. */
import MockAdapter from 'axios-mock-adapter'
import { afterEach, beforeEach, expect, it } from 'vitest'

import { apiClient } from '../client'
import { createItem, findSimilarItems, getItem, getItems, updateItem } from '../items'
import { useClosetStore } from '@/stores/wardrobeStore'

const oldRow = {
  id: 'i1', name: 'Coat', category: 'outerwear', condition: 'clean',
  colors: null, materials: null, seasonal_tags: null, occasion_tags: null, tags: null, images: null,
}
const lists = { colors: [], materials: [], seasonal_tags: [], occasion_tags: [], tags: [], images: [] }
let api: MockAdapter

beforeEach(() => {
  api = new MockAdapter(apiClient)
  api.onGet(/items\?/).reply(200, { data: { items: [oldRow], total: 1, page: 1, total_pages: 1 } })
  api.onGet(/similar/).reply(200, { data: { items: [oldRow], source_item_id: 'i0' } })
  api.onAny().reply(200, { data: oldRow })
})
afterEach(() => api.restore())

it.each([
  ['the closet list', async () => (await getItems()).items[0]],
  ['one item', () => getItem('i1')],
  ['a new item', () => createItem({} as never)],
  ['a changed item', () => updateItem('i1', {})],
  ['similar items', async () => (await findSimilarItems('i0')).items[0]],
])('%s has lists', async (_what, read) => {
  expect(await read()).toMatchObject({ id: 'i1', name: 'Coat', ...lists })
})

it('the colour filter works on a closet with an old row', async () => {
  useClosetStore.getState().reset()
  await useClosetStore.getState().fetchItems(true)
  expect(() => useClosetStore.getState().setFilter('color', 'Black')).not.toThrow()
  expect(useClosetStore.getState().filteredItems).toEqual([])
})
