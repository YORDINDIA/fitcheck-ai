import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import * as fc from 'fast-check'

const mocks = vi.hoisted(() => ({
  onEvent: undefined as undefined | ((event: { type: string; data: unknown }) => void),
  onStreamEnded: undefined as undefined | (() => void),
  cancelBatchJob: vi.fn(),
}))

vi.mock('../useBatchSSE', () => ({
  useBatchSSE: (options: {
    onEvent: (event: { type: string; data: unknown }) => void
    onStreamEnded: () => void
  }) => {
    mocks.onEvent = options.onEvent
    mocks.onStreamEnded = options.onStreamEnded
    return { isConnected: false, disconnect: () => {} }
  },
}))

vi.mock('@/api/batch', () => ({
  startBatchExtractionMultipart: vi.fn(),
  cancelBatchJob: mocks.cancelBatchJob,
  getBatchJobStatus: vi.fn(),
}))

import { getBatchJobStatus, startBatchExtractionMultipart } from '@/api/batch'
import useBatchExtraction from '../useBatchExtraction'
import { logger } from '@/lib/logger'
import type { DetectedItem } from '@/types'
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

  it('a late failure event leaves a regenerated photo alone', () => {
    imageExtractionComplete()
    generationStarted()
    act(() => hook.current.updateItem('t1', { status: 'generated', generatedImageUrl: 'new.png' }))
    emit('item_generation_failed', {
      temp_id: 't1', image_id: 'img-1', error: 'no photo', completed_count: 0, failed_count: 1, total_items: 1,
    })
    expect(useBatchExtractionStore.getState().allDetectedItems[0]).toMatchObject({
      status: 'generated', generatedImageUrl: 'new.png',
    })
    expect(useBatchExtractionStore.getState().allDetectedItems[0].generationError).toBeUndefined()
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

it.each<[string, () => void | Promise<void>]>([
  ['job_failed', () => emit('job_failed', { error: 'out of memory' })],
  ['job_cancelled', () => emit('job_cancelled')],
  ['job_complete without a photo', () => emit('job_complete', { items: [extractedItem] })],
  ['a finished status', () => poll({ status: 'completed', items: [extractedItem] })],
  ['a job that is gone', () => poll(Promise.reject({ response: { status: 404 } }))],
  ['two minutes without an answer', () => poll(Promise.reject(new Error('offline')), 130_000)],
])('stops waiting for a photo after %s', async (_end, end) => {
  resetBatchExtractionStore()
  useBatchExtractionStore.setState({ step: 'review', jobId: JOB })
  renderHook(() => useBatchExtraction())
  imageExtractionComplete()
  generationStarted()
  expect(itemStatus()).toBe('generating')
  await end()
  expect(useBatchExtractionStore.getState().allDetectedItems).toMatchObject([
    { status: 'failed', generationError: expect.stringContaining('No studio photo') },
  ])
  resetBatchExtractionStore()
})

it('keeps waiting while the job runs, and takes a fresh link to the same photo', async () => {
  resetBatchExtractionStore()
  useBatchExtractionStore.setState({ step: 'review', jobId: JOB })
  renderHook(() => useBatchExtraction())
  imageExtractionComplete()
  generationStarted()
  await poll({ status: 'generating', items: [extractedItem] })
  expect(itemStatus()).toBe('generating')

  const photo = (link: string) => ({ temp_id: 't1', generated_image_url: link, generated_image_storage_path: 'job/path' })
  emit('item_generation_complete', { ...photo('old-link'), completed_count: 1, total_items: 1 })
  emit('job_complete', { items: [{ ...extractedItem, ...photo('new-link') }] })
  expect(useBatchExtractionStore.getState().allDetectedItems[0].generatedImageUrl).toBe('new-link')
  resetBatchExtractionStore()
})

/** Lets the recovery poll run against one answer. */
async function poll(answer: unknown, ms = 0) {
  vi.useFakeTimers({ toFake: ['setTimeout', 'Date'] })
  vi.mocked(getBatchJobStatus).mockReset().mockImplementation(async () => (await answer) as never)
  try {
    mocks.onStreamEnded!()
    await vi.advanceTimersByTimeAsync(ms)
  } finally {
    vi.useRealTimers()
  }
}

it('no order of job events, replays included, takes back what the user has', () => {
  const warn = vi.spyOn(logger, 'warn').mockImplementation(() => {})
  const hook = renderHook(() => useBatchExtraction()).result
  const RANK = { detected: 0, generating: 1, failed: 2, generated: 3, deleted: 4 }
  let jobPath: string | undefined
  const jobPhoto = () => ({ generated_image_url: 'job.png', generated_image_storage_path: jobPath })
  const item = () => useBatchExtractionStore.getState().allDetectedItems[0]
  const events: Record<string, () => void> = {
    extracted: imageExtractionComplete,
    generationStarted,
    photo: () => emit('item_generation_complete', { temp_id: 't1', ...jobPhoto(), completed_count: 1, total_items: 1 }),
    // The event history keeps no image data, only the path.
    photoWithoutLink: () =>
      emit('item_generation_complete', { temp_id: 't1', generated_image_storage_path: jobPath, completed_count: 1, total_items: 1 }),
    noPhoto: () => emit('item_generation_failed', { temp_id: 't1', error: 'no photo', failed_count: 1 }),
    done: () => emit('job_complete', { items: [{ ...extractedItem, ...jobPhoto() }] }),
    doneWithoutPhoto: () => emit('job_complete', { items: [{ ...extractedItem, generation_error: 'no photo' }] }),
    failed: () => emit('job_failed', { error: 'x' }),
  }
  const terminal = ['done', 'doneWithoutPhoto', 'failed']
  const step = fc.constantFrom(...Object.keys(events), 'replay', 'regenerate', 'regenerateFails', 'delete')
  try {
    fc.assert(
      fc.property(fc.array(step, { maxLength: 12 }), fc.boolean(), fc.boolean(), (steps, hasPath, jobHasPath) => {
        jobPath = jobHasPath ? 'job/path' : undefined
        useBatchExtractionStore.setState({ ...initialState, step: 'extracting', jobId: JOB })
        imageExtractionComplete()
        const history = ['extracted']
        const mine = { generatedImageUrl: 'mine.png', generatedImageStoragePath: hasPath ? 'mine/path' : undefined }
        let isMine = false
        const check = (name: string) => {
          const before = item()
          events[name]()
          expect(RANK[item().status]).toBeGreaterThanOrEqual(RANK[before.status])
          if (terminal.includes(name)) expect(item().status).not.toBe('generating')
          if (isMine) expect(item()).toMatchObject(mine)
          else if (item().generatedImageUrl) expect(item().generatedImageStoragePath).toBe(jobPath)
          if (before.generatedImageUrl) expect(item().generatedImageUrl).toBeTruthy()
          if (item().status !== 'deleted') {
            expect(Boolean(item().generationError)).toBe(item().status === 'failed')
          }
        }
        for (const name of steps) {
          const wasDeleted = item().status === 'deleted'
          if (name === 'replay') history.forEach(check)
          else if (name === 'delete') act(() => hook.current.deleteItem('t1'))
          else if (name === 'regenerate') {
            act(() => hook.current.updateItem('t1', { ...mine, status: 'generated', generationError: undefined }))
            isMine = isMine || item().status !== 'deleted'
          } else if (name === 'regenerateFails') {
            act(() => hook.current.updateItem('t1', { status: 'failed', generationError: 'busy' }))
          } else {
            check(name)
            history.push(name)
          }
          if (wasDeleted) expect(item().status).toBe('deleted')
        }
      }),
    )
  } finally {
    warn.mockRestore()
    resetBatchExtractionStore()
  }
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

  it('shows no error for an upload that fails after it was cancelled', async () => {
    vi.mocked(startBatchExtractionMultipart).mockImplementation(
      () => new Promise((_resolve, reject) => (answer = () => reject(new Error('offline'))))
    )
    start()
    await uploadStarted()
    await act(() => hook.current.cancel())
    await finishUpload()
    expect(useBatchExtractionStore.getState()).toEqual(initialState)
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

it('a late status answer never moves an item backwards', async () => {
  resetBatchExtractionStore()
  const warn = vi.spyOn(logger, 'warn').mockImplementation(() => {})
  renderHook(() => useBatchExtraction())
  const RANK = { detected: 0, generating: 1, failed: 2, generated: 3, deleted: 4 }
  const base = {
    tempId: 't1', category: 'tops', colors: [], confidence: 1, detailedDescription: '',
    name: 'My shirt', includeInWardrobe: false, occasion_tags: ['party'],
  } as unknown as DetectedItem
  const photo = (from: string) => ({ generatedImageUrl: `${from}.png`, generatedImageStoragePath: `${from}/path` })
  const local = fc.constantFrom<Partial<DetectedItem>>(
    { status: 'detected' },
    { status: 'generating' },
    { status: 'failed', generationError: 'x' },
    { status: 'generated', ...photo('server') },
    // Regenerated in the review: the job still has its own photo, or its failure.
    { status: 'generated', ...photo('regenerated') },
    { status: 'deleted' },
    { status: 'deleted', ...photo('server') },
  )
  const answer = fc.record({
    job: fc.constantFrom('pending', 'extracting', 'generating', 'completed', 'failed', 'cancelled'),
    item: fc.constantFrom(
      null,
      {},
      { generation_error: 'no photo' },
      { generated_image_url: 'server.png', generated_image_storage_path: 'server/path' },
    ),
  })
  vi.useFakeTimers({ toFake: ['setTimeout'] })
  try {
    await fc.assert(
      fc.asyncProperty(local, fc.array(answer, { minLength: 1, maxLength: 3 }), async (start, answers) => {
        useBatchExtractionStore.setState({
          ...initialState, step: 'review', jobId: JOB, allDetectedItems: [{ ...base, ...start }],
        })
        for (const { job, item } of answers) {
          const before = useBatchExtractionStore.getState().allDetectedItems[0]
          vi.mocked(getBatchJobStatus).mockResolvedValueOnce({
            status: job,
            items: item ? [{ ...extractedItem, ...item }] : [],
          } as never)
          mocks.onStreamEnded!()
          await vi.advanceTimersByTimeAsync(5_000)
          const after = useBatchExtractionStore.getState().allDetectedItems[0]

          expect(RANK[after.status]).toBeGreaterThanOrEqual(RANK[before.status])
          expect(after).toMatchObject({ name: 'My shirt', includeInWardrobe: false, occasion_tags: ['party'] })
          if (before.generatedImageUrl) {
            expect(after.generatedImageUrl).toBe(before.generatedImageUrl)
            expect(after.generatedImageStoragePath).toBe(before.generatedImageStoragePath)
          }
          expect(Boolean(after.generationError)).toBe(after.status === 'failed')
        }
      }),
    )
  } finally {
    warn.mockRestore()
    vi.useRealTimers()
    resetBatchExtractionStore()
  }
})
