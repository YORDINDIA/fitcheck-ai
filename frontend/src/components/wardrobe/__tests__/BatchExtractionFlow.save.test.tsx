/** What the review saves: once per piece, and the photo that is on the screen. */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import * as fc from 'fast-check'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

vi.mock('@/hooks/useBatchSSE', () => ({ useBatchSSE: () => ({ isConnected: false, disconnect: () => {} }) }))
vi.mock('@/api/items', () => ({
  checkDuplicatesQueued: vi.fn(async () => ({ has_duplicates: false, duplicates: [], threshold: 1 })),
  createItem: vi.fn(),
  uploadItemImages: vi.fn(),
}))
vi.mock('@/api/ai', () => ({ generateProductImage: vi.fn() }))
vi.mock('@/lib/outfit-from-upload', () => ({
  createOutfitsFromUploads: vi.fn(async () => {}),
  createOutfitFromSavedItems: vi.fn(async () => {}),
}))

import { generateProductImage } from '@/api/ai'
import { createItem } from '@/api/items'
import { resetBatchExtractionStore, useBatchExtractionStore } from '@/stores/batchExtractionStore'
import type { DetectedItem } from '@/types'
import { BatchExtractionFlow } from '../BatchExtractionFlow'

const piece = (tempId: string) => ({
  tempId, category: 'tops', colors: [], confidence: 1, detailedDescription: '', name: tempId,
  status: 'generated', generatedImageUrl: 'job.png', generatedImageStoragePath: 'job/path',
}) as unknown as DetectedItem
const review = (ids: string[]) =>
  useBatchExtractionStore.setState({ step: 'review', jobId: 'j', extractionProgress: 100, allDetectedItems: ids.map(piece) })
const onUploadComplete = vi.fn()
const open = () =>
  render(<MemoryRouter><BatchExtractionFlow onUploadComplete={onUploadComplete} /></MemoryRouter>)
const save = () => fireEvent.click(screen.getByText(/^save \d+ item/i))

beforeEach(() => {
  resetBatchExtractionStore()
  vi.clearAllMocks()
  vi.mocked(createItem).mockResolvedValue({ id: 'saved' } as never)
})
afterEach(() => vi.useRealTimers())

it('a repeated save sends the same request id for a piece, and never shares it', async () => {
  vi.spyOn(console, 'info').mockImplementation(() => {})
  vi.useFakeTimers()
  const answer = fc.constantFrom('saved', 'lost', 429, 500, 503, 422)
  await fc.assert(
    fc.asyncProperty(
      fc.uniqueArray(fc.uuid(), { minLength: 1, maxLength: 2 }),
      fc.array(answer, { maxLength: 16 }),
      async (ids, answers) => {
        vi.mocked(createItem).mockClear()
        const left = [...answers]
        vi.mocked(createItem).mockImplementation(async () => {
          const next = left.shift() ?? 'saved'
          if (next === 'lost') throw new Error('Network Error')
          if (next !== 'saved') throw Object.assign(new Error('refused'), { status: next })
          return { id: 'saved' } as never
        })
        act(() => review(ids))
        open()
        try {
          for (let round = 0; round < 2; round++) {
            act(() => review(ids))
            act(save)
            await act(() => vi.advanceTimersByTimeAsync(11_000))
          }
        } finally {
          cleanup()
          resetBatchExtractionStore()
        }

        const sent = new Map(ids.map((id) => [id, new Set<string>()]))
        for (const [body] of vi.mocked(createItem).mock.calls) sent.get(body.name)!.add(body.client_request_id!)
        for (const keys of sent.values()) expect(keys.size).toBe(1)
        const keys = [...sent.values()].flatMap((set) => [...set])
        expect(new Set(keys).size).toBe(ids.length)
        for (const key of keys) expect(key.length).toBeLessThanOrEqual(64)
      },
    ),
    { numRuns: 8 },
  )
  // The first render of the whole flow is slow on a busy machine.
}, 20_000)

it('saves a regenerated photo with its own storage path', async () => {
  vi.mocked(generateProductImage).mockResolvedValue({ image_url: 'new.png', storage_path: 'new/path' } as never)
  review(['shirt'])
  open()
  fireEvent.click(screen.getByRole('button', { name: /regenerate/i }))
  await waitFor(() =>
    expect(useBatchExtractionStore.getState().allDetectedItems[0].generatedImageUrl).toBe('new.png'),
  )
  await act(async () => save())
  await waitFor(() => expect(onUploadComplete).toHaveBeenCalled())
  expect(vi.mocked(createItem).mock.calls[0][0].images).toEqual([
    { image_url: 'new.png', thumbnail_url: 'new.png', storage_path: 'new/path', is_primary: true },
  ])
})

it.each(['arrives', 'fails'])('an item deleted while its new photo is made stays deleted when the photo %s', async (how) => {
  let finish!: () => void
  vi.mocked(generateProductImage).mockImplementation(
    () =>
      new Promise((resolve, reject) => {
        finish = () =>
          how === 'arrives'
            ? resolve({ image_url: 'new.png', storage_path: 'new/path' } as never)
            : reject(new Error('busy'))
      }),
  )
  review(['shirt', 'shoe'])
  open()
  fireEvent.click(screen.getAllByRole('button', { name: /regenerate/i })[0])
  await waitFor(() => expect(generateProductImage).toHaveBeenCalled())
  fireEvent.click(screen.getAllByRole('button', { name: 'Delete item' })[0])
  fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
  expect(screen.getAllByRole('button', { name: /regenerate/i })).toHaveLength(1)

  await act(async () => finish())
  expect(screen.getAllByRole('button', { name: /regenerate/i })).toHaveLength(1)
  await act(async () => save())
  await waitFor(() => expect(onUploadComplete).toHaveBeenCalled())
  expect(vi.mocked(createItem).mock.calls.map(([body]) => body.name)).toEqual(['shoe'])
})
