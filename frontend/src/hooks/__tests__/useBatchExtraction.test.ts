import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook } from '@testing-library/react'

const mocks = vi.hoisted(() => ({
  onEvent: undefined as undefined | ((event: { type: string; data: unknown }) => void),
  cancelBatchJob: vi.fn(),
}))

vi.mock('../useBatchSSE', () => ({
  useBatchSSE: (options: { onEvent: (event: { type: string; data: unknown }) => void }) => {
    mocks.onEvent = options.onEvent
    return { isConnected: false, disconnect: () => {} }
  },
}))

vi.mock('@/api/batch', () => ({
  startBatchExtractionMultipart: vi.fn(),
  cancelBatchJob: mocks.cancelBatchJob,
  getBatchJobStatus: vi.fn(),
}))

import { startBatchExtractionMultipart } from '@/api/batch'
import useBatchExtraction from '../useBatchExtraction'
import { logger } from '@/lib/logger'
import { initialState, resetBatchExtractionStore, useBatchExtractionStore } from '@/stores/batchExtractionStore'
import { useOutfitStore } from '@/stores/outfitStore'

const JOB = 'job-1'
const TS = '2025-01-01T00:00:00Z'

function emit(type: string, data: Record<string, unknown> = {}) {
  act(() => {
    mocks.onEvent?.({ type, data: { job_id: JOB, timestamp: TS, ...data } })
  })
}

const extractedItem = {
  temp_id: 't1',
  category: 'tops',
  colors: ['blue'],
  confidence: 0.9,
  status: 'detected',
}

function imageExtractionComplete() {
  emit('image_extraction_complete', {
    image_id: 'img-1',
    items: [extractedItem],
    items_count: 1,
    completed_count: 1,
    total_images: 1,
  })
}

function generationStarted() {
  emit('generation_started', { total_items: 1, batch_size: 5, total_batches: 1 })
}

function itemGenerationComplete() {
  emit('item_generation_complete', {
    temp_id: 't1',
    image_id: 'img-1',
    generated_image_url: 'https://cdn.example/t1.png',
    completed_count: 1,
    total_items: 1,
  })
}

const step = () => useBatchExtractionStore.getState().step
const itemStatus = () =>
  useBatchExtractionStore.getState().allDetectedItems.find((i) => i.tempId === 't1')?.status

describe('useBatchExtraction step and replay guards', () => {
  let hook: { current: ReturnType<typeof useBatchExtraction> }

  beforeEach(() => {
    resetBatchExtractionStore()
    mocks.cancelBatchJob.mockReset().mockResolvedValue(undefined)
    URL.revokeObjectURL = vi.fn()
    useBatchExtractionStore.setState({
      step: 'extracting',
      jobId: JOB,
      images: [
        {
          imageId: 'img-1',
          file: new File(['x'], 'a.jpg', { type: 'image/jpeg' }),
          previewUrl: '',
          status: 'extracting',
        },
      ],
    })
    hook = renderHook(() => useBatchExtraction()).result
  })

  afterEach(() => {
    resetBatchExtractionStore()
  })

  it('a replayed extraction_started cannot pull review back to extracting', () => {
    imageExtractionComplete()
    expect(step()).toBe('review')

    emit('extraction_started', { total_images: 1 })

    expect(step()).toBe('review')
  })

  it('a replayed extraction_started cannot interrupt saving', () => {
    imageExtractionComplete()
    act(() => hook.current.proceedToSaving())
    expect(step()).toBe('saving')

    emit('extraction_started', { total_images: 1 })

    expect(step()).toBe('saving')
  })

  it('a replayed image_extraction_complete cannot move a generating item back to detected', () => {
    imageExtractionComplete()
    generationStarted()
    expect(itemStatus()).toBe('generating')

    imageExtractionComplete()

    expect(itemStatus()).toBe('generating')
    expect(useBatchExtractionStore.getState().allDetectedItems).toHaveLength(1)
  })

  it('a replayed image_extraction_complete cannot move a generated item back to detected', () => {
    imageExtractionComplete()
    generationStarted()
    itemGenerationComplete()
    expect(itemStatus()).toBe('generated')

    imageExtractionComplete()

    expect(itemStatus()).toBe('generated')
    expect(step()).toBe('review')
  })

  it('proceedToSaving is rejected outside review', () => {
    act(() => hook.current.proceedToSaving())
    expect(step()).toBe('extracting')
  })

  it('job_cancelled returns the step to select', () => {
    imageExtractionComplete()
    emit('job_cancelled')
    expect(step()).toBe('select')
  })

  it('cancel() resets the store to the select step', async () => {
    imageExtractionComplete()
    await act(async () => {
      await hook.current.cancel()
    })
    const state = useBatchExtractionStore.getState()
    expect(state.step).toBe('select')
    expect(state.jobId).toBeNull()
    expect(state.allDetectedItems).toEqual([])
    expect(state.images).toEqual([])
  })

  it('a replayed generation_started leaves a generated item alone without a rejected-move warning', () => {
    imageExtractionComplete()
    generationStarted()
    itemGenerationComplete()
    expect(itemStatus()).toBe('generated')
    const warn = vi.spyOn(logger, 'warn')

    generationStarted()

    expect(itemStatus()).toBe('generated')
    expect(warn).not.toHaveBeenCalledWith(expect.stringContaining('Batch item status move rejected'))
    warn.mockRestore()
  })

  it('reset() (save complete path) returns the store to the select step', () => {
    imageExtractionComplete()
    act(() => hook.current.reset())
    expect(step()).toBe('select')
    expect(useBatchExtractionStore.getState().jobId).toBeNull()
  })
})

function serverItem(status: string, extra: Record<string, unknown> = {}) {
  return {
    temp_id: 't1',
    image_id: 'img-1',
    category: 'tops',
    colors: ['blue'],
    confidence: 0.9,
    status,
    ...extra,
  }
}

function jobComplete(items: Record<string, unknown>[]) {
  emit('job_complete', { items, total_items: items.length, status: 'completed' })
}

describe('useBatchExtraction merge with server snapshots', () => {
  let hook: { current: ReturnType<typeof useBatchExtraction> }

  beforeEach(() => {
    resetBatchExtractionStore()
    mocks.cancelBatchJob.mockReset().mockResolvedValue(undefined)
    URL.revokeObjectURL = vi.fn()
    useBatchExtractionStore.setState({
      step: 'extracting',
      jobId: JOB,
      images: [
        {
          imageId: 'img-1',
          file: new File(['x'], 'a.jpg', { type: 'image/jpeg' }),
          previewUrl: '',
          status: 'extracting',
        },
      ],
    })
    hook = renderHook(() => useBatchExtraction()).result
  })

  afterEach(() => {
    resetBatchExtractionStore()
  })

  it('a stale server item at detected cannot move a local generated item back to detected', () => {
    imageExtractionComplete()
    generationStarted()
    itemGenerationComplete()
    expect(itemStatus()).toBe('generated')

    jobComplete([serverItem('detected')])

    expect(itemStatus()).toBe('generated')
    expect(useBatchExtractionStore.getState().allDetectedItems[0].generatedImageUrl).toBe(
      'https://cdn.example/t1.png'
    )
  })

  it('a stale server item at detected cannot move a local failed item back to detected', () => {
    imageExtractionComplete()
    generationStarted()
    emit('item_generation_failed', {
      temp_id: 't1',
      image_id: 'img-1',
      error: 'boom',
      completed_count: 0,
      failed_count: 1,
      total_items: 1,
    })
    expect(itemStatus()).toBe('failed')

    jobComplete([serverItem('detected')])

    expect(itemStatus()).toBe('failed')
  })

  it('a server item at generated moves a local detected item forward to generated', () => {
    imageExtractionComplete()
    expect(itemStatus()).toBe('detected')

    jobComplete([
      serverItem('generated', { generated_image_url: 'https://cdn.example/t1.png' }),
    ])

    expect(itemStatus()).toBe('generated')
  })

  it('a user-deleted item stays deleted after a merge with any server status', () => {
    imageExtractionComplete()
    act(() => hook.current.deleteItem('t1'))
    expect(itemStatus()).toBe('deleted')

    for (const status of ['detected', 'generating', 'generated', 'failed']) {
      jobComplete([serverItem(status, status === 'generated' ? { generated_image_url: 'https://cdn.example/t1.png' } : {})])
      expect(itemStatus()).toBe('deleted')
    }
  })
})

describe('useBatchExtraction while the photos upload', () => {
  let answer: ((job: unknown) => void) | undefined
  let hook: { current: ReturnType<typeof useBatchExtraction> }
  let done: Promise<void>
  const start = () => act(() => void (done = hook.current.startExtraction()))
  const uploadStarted = () => vi.waitFor(() => expect(answer).toBeDefined())
  const finishUpload = () =>
    act(async () => {
      answer!({ job_id: 'late' })
      await done
    })

  beforeEach(() => {
    URL.revokeObjectURL = vi.fn()
    resetBatchExtractionStore()
    answer = undefined
    mocks.cancelBatchJob.mockReset().mockResolvedValue(undefined)
    vi.mocked(startBatchExtractionMultipart)
      .mockReset()
      .mockImplementation(() => new Promise((resolve) => (answer = resolve)) as never)
    useBatchExtractionStore.setState({
      images: [{ imageId: 'img-1', file: new File(['x'], 'a.jpg'), previewUrl: '', status: 'pending' }],
    })
    hook = renderHook(() => useBatchExtraction()).result
  })

  it.each([
    ['cancel', () => hook.current.cancel()],
    ['reset', async () => hook.current.reset()],
  ])('%s stops the job as soon as its id is known', async (_how, stop) => {
    start()
    await uploadStarted()
    await act(stop)
    expect(mocks.cancelBatchJob).not.toHaveBeenCalled()

    vi.mocked(startBatchExtractionMultipart).mock.calls[0][1]?.onUploadProgress?.(80)
    await finishUpload()
    expect(mocks.cancelBatchJob).toHaveBeenCalledTimes(1)
    expect(mocks.cancelBatchJob.mock.calls[0][0]).toBe('late')
    expect(useBatchExtractionStore.getState()).toEqual(initialState)
  })

  it('leaves a new upload alone when the cancelled one answers', async () => {
    start()
    await uploadStarted()
    const answerFirst = answer!
    const firstDone = done
    await act(() => hook.current.cancel())

    answer = undefined
    useBatchExtractionStore.setState({
      images: [{ imageId: 'img-2', file: new File(['y'], 'b.jpg'), previewUrl: '', status: 'pending' }],
    })
    start()
    await uploadStarted()
    await act(async () => {
      answerFirst({ job_id: 'first' })
      await firstDone
    })
    expect(mocks.cancelBatchJob.mock.calls.map(([id]) => id)).toEqual(['first'])
    expect(step()).toBe('uploading')

    await finishUpload()
    expect(useBatchExtractionStore.getState()).toMatchObject({ jobId: 'late', step: 'extracting' })
  })

  it('uploads nothing when cancelled before the photos are ready', async () => {
    start()
    await act(() => hook.current.cancel())
    await act(() => done)
    expect(startBatchExtractionMultipart).not.toHaveBeenCalled()
  })

  it('keeps the job when a photo preview arrives during the upload', async () => {
    start()
    await uploadStarted()
    useBatchExtractionStore.setState((prev) => ({
      images: prev.images.map((image) => ({ ...image, previewUrl: 'data:,' })),
    }))
    await finishUpload()
    expect(mocks.cancelBatchJob).not.toHaveBeenCalled()
    expect(useBatchExtractionStore.getState()).toMatchObject({ jobId: 'late', step: 'extracting' })
  })

  it('sends no request for a job that answers after sign-out', async () => {
    start()
    await uploadStarted()
    act(() => {
      useOutfitStore.getState().reset()
      resetBatchExtractionStore()
    })
    await finishUpload()
    // It would go out signed out, or as the next account.
    expect(mocks.cancelBatchJob).not.toHaveBeenCalled()
    expect(useBatchExtractionStore.getState()).toEqual(initialState)
  })
})
