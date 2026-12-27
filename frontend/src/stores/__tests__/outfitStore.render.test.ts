/** Preview, manual generate and auto generate share one render: same checks, one toast at most. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import MockAdapter from 'axios-mock-adapter'

vi.mock('@/api/outfits', () => ({
  getAvailableItems: vi.fn(),
  uploadOutfitImage: vi.fn(),
  generateOutfitVisualization: vi.fn(),
  failOutfitGeneration: vi.fn(),
}))
vi.mock('@/lib/toast-utils', () => ({
  showApiError: vi.fn(),
  showWarning: vi.fn(),
  showNetworkError: vi.fn(),
}))

import { apiClient } from '@/api/client'
import * as outfitsApi from '@/api/outfits'
import { ENDPOINTS } from '@/lib/endpoints'
import * as toasts from '@/lib/toast-utils'
import { useOutfitStore } from '@/stores/outfitStore'
import { useUpgradePromptStore } from '@/stores/upgradePromptStore'
import type { Outfit } from '@/types'

const store = () => useOutfitStore.getState()
const toastCount = () =>
  [toasts.showApiError, toasts.showWarning, toasts.showNetworkError].reduce(
    (sum, toast) => sum + vi.mocked(toast).mock.calls.length,
    0,
  )
const settled = (status: string) =>
  vi.waitFor(() => expect(store().generatingOutfits.get('o1')?.status ?? 'done').toBe(status))

const flows = {
  preview: () => store().generateOutfitPreview([{ item_id: 'i1', name: 'Shirt', category: 'tops', colors: [] } as never]),
  manual: () => store().startGeneration('o1', { pose: 'side' }),
  auto: async () => store().startGenerationForNewOutfit('o1', { useSourcePhoto: true }),
}
const isFailed = (flow: keyof typeof flows) =>
  flow === 'preview'
    ? vi.waitFor(() => expect(store().previewStatus).toBe('failed'))
    : settled('failed')

let api: MockAdapter

beforeEach(() => {
  vi.clearAllMocks()
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.spyOn(console, 'info').mockImplementation(() => {})
  api = new MockAdapter(apiClient)
  store().reset()
  const outfit = {
    id: 'o1', name: 'Look', item_ids: ['i1'], style: 'formal',
    images: [{ id: 'old', is_primary: true }],
  } as unknown as Outfit
  useOutfitStore.setState({ outfits: [outfit], selectedOutfit: outfit })
  vi.mocked(outfitsApi.getAvailableItems).mockResolvedValue([
    { id: 'i1', name: 'Shirt', category: 'tops', colors: [] },
  ] as never)
  vi.mocked(outfitsApi.generateOutfitVisualization).mockResolvedValue({ generation_id: 'g1' } as never)
  vi.mocked(outfitsApi.failOutfitGeneration).mockResolvedValue(undefined as never)
  vi.mocked(outfitsApi.uploadOutfitImage).mockResolvedValue({ id: 'new', image_url: 'u', is_primary: true } as never)
  useUpgradePromptStore.setState({ isOpen: false } as never)
})

afterEach(() => {
  vi.useRealTimers()
  api.restore()
  vi.restoreAllMocks()
})

describe.each(Object.keys(flows) as Array<keyof typeof flows>)('%s render', (flow) => {
  it('fails when the backend returns no image', async () => {
    api.onPost(ENDPOINTS.AI.GENERATE_OUTFIT).reply(200, { data: { prompt: 'p', model: 'm', provider: 'x' } })
    await flows[flow]()
    await isFailed(flow)
    expect(outfitsApi.uploadOutfitImage).not.toHaveBeenCalled()
    expect(store().previewImageDataUrl).toBeNull()
  })

  it('toasts a repeated server failure at most once', async () => {
    vi.useFakeTimers()
    api.onPost(ENDPOINTS.AI.GENERATE_OUTFIT).reply(500, { error: 'down' })
    const done = flows[flow]()
    await vi.advanceTimersByTimeAsync(120_000)
    await done
    expect(api.history.post).toHaveLength(4)
    expect(toastCount()).toBe(flow === 'preview' ? 0 : 1)
    await isFailed(flow)
  })

  it('opens the upgrade prompt for the plan limit, without a toast', async () => {
    api.onPost(ENDPOINTS.AI.GENERATE_OUTFIT).reply(429, { error: 'limit', code: 'RATE_LIMIT_EXCEEDED' })
    const open = vi.spyOn(useUpgradePromptStore.getState(), 'open')
    await flows[flow]()
    await isFailed(flow)
    expect(open).toHaveBeenCalledTimes(1)
    expect(toastCount()).toBe(0)
  })
})

describe('what each flow keeps for itself', () => {
  beforeEach(() => {
    api.onPost(ENDPOINTS.AI.GENERATE_OUTFIT).reply(200, {
      data: { image_base64: 'aGk=', prompt: 'p', model: 'm', provider: 'x' },
    })
  })
  const sent = () => JSON.parse(api.history.post[0].data)

  it('preview: draft style, front pose, no source photo, no upload', async () => {
    useOutfitStore.setState({ creationStyle: undefined })
    await flows.preview()
    expect(sent()).toMatchObject({ style: 'casual', pose: 'standing front', lighting: 'studio', use_source_photo: false })
    expect(store()).toMatchObject({
      previewStatus: 'ready',
      previewImageDataUrl: 'data:image/png;base64,aGk=',
      previewMeta: { prompt: 'p', model: 'm', provider: 'x' },
    })
    expect(outfitsApi.uploadOutfitImage).not.toHaveBeenCalled()
  })

  it('manual: chosen pose, generation id as the upload key', async () => {
    await flows.manual()
    expect(sent()).toMatchObject({ style: 'formal', pose: 'standing side', lighting: 'studio', use_source_photo: false })
    expect(vi.mocked(outfitsApi.uploadOutfitImage).mock.calls[0][2]).toMatchObject({
      isPrimary: true, pose: 'side', generation_id: 'g1', client_request_id: 'g1',
    })
    expect(store().generatedImageUrl).toBe('u')
  })

  it('auto: source photo when asked, its own upload key', async () => {
    await flows.auto()
    await settled('done')
    expect(sent()).toMatchObject({ style: 'formal', pose: 'standing front', use_source_photo: true })
    expect(vi.mocked(outfitsApi.uploadOutfitImage).mock.calls[0][2]?.client_request_id).toMatch(/^auto-o1-/)
  })

  it.each(['manual', 'auto'] as const)('%s: the new look becomes the only primary, in the list and the open pane', async (flow) => {
    await flows[flow]()
    await settled('done')
    for (const outfit of [store().outfits[0], store().selectedOutfit!]) {
      expect(outfit.images.map((i) => [i.id, i.is_primary])).toEqual([['old', false], ['new', true]])
    }
  })
})
