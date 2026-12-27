/** A run that was cancelled, reset or replaced must not write into the wizard again. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as fc from 'fast-check'

vi.mock('@/api/photoshoot', () => ({
  getPhotoshootUsage: vi.fn(() => new Promise(() => undefined)),
  startPhotoshootJob: vi.fn(),
  getPhotoshootJobStatus: vi.fn(),
  cancelPhotoshootJob: vi.fn(),
  subscribeToPhotoshootEvents: vi.fn(),
}))
vi.mock('@/lib/replayable-preview', () => ({ fileToReplayablePreview: vi.fn(async () => 'data:,') }))
vi.mock('@/lib/utils', () => ({ fileToBase64: vi.fn(async () => 'AAAA') }))
vi.mock('@/lib/analytics', () => ({
  ensureSessionRecording: vi.fn(), setPersonProperties: vi.fn(), trackEvent: vi.fn(),
}))
vi.mock('@/stores/subscriptionStore', () => ({ invalidateUsageCache: vi.fn() }))

import { skipToast } from '@/api/client'
import * as api from '@/api/photoshoot'
import { invalidateUsageCache } from '@/stores/subscriptionStore'
import { usePhotoshootStore } from '../photoshootStore'

type Send = (event: { type: string; data: unknown }) => void
const store = () => usePhotoshootStore.getState()
const flush = () => new Promise((resolve) => setTimeout(resolve, 0))
const image = (job: string, index: number) => ({ id: `${job}-${index}`, index, image_url: 'x' })

/** Start requests answer only when told to; streams are captured by job id. */
const starts: Array<{ job: string; answer: () => void; fail: () => void }> = []
const streams = new Map<string, Send>()

beforeEach(() => {
  vi.clearAllMocks()
  starts.length = 0
  streams.clear()
  vi.spyOn(console, 'warn').mockImplementation(() => {})
  let n = 0
  vi.mocked(api.startPhotoshootJob).mockImplementation(() => {
    n += 1
    const job = `job-${n}`
    return new Promise((resolve, reject) =>
      starts.push({
        job,
        answer: () => resolve({ job_id: job, status: 'pending', message: '' } as never),
        fail: () => reject(new Error('start failed')),
      }),
    )
  })
  vi.mocked(api.cancelPhotoshootJob).mockResolvedValue(undefined)
  vi.mocked(api.subscribeToPhotoshootEvents).mockImplementation(((job: string, onMessage: Send) => {
    streams.set(job, onMessage)
    return () => streams.delete(job)
  }) as never)
  store().reset()
  prepare(10)
})

function prepare(numImages: number) {
  usePhotoshootStore.setState({
    usage: { remaining: 100 } as never,
    photos: [new File(['x'], 'look.png')],
    currentStep: 'configure',
    numImages,
    error: null,
  })
}

async function run(count: number, failed: number[] = []) {
  usePhotoshootStore.setState({ currentStep: 'configure', numImages: count })
  const done = store().generate()
  await flush()
  const start = starts[starts.length - 1]
  start.answer()
  await flush()
  const send = streams.get(start.job)!
  for (let i = 0; i < count; i++) {
    if (failed.includes(i)) send({ type: 'image_failed', data: { index: i, failed_count: failed.length } })
    else send({ type: 'image_complete', data: image(start.job, i) })
  }
  send({ type: 'job_complete', data: {} })
  await done
}

describe('photoshoot runs', () => {
  it('a second run shows only its own images and failures', async () => {
    await run(10, [3])
    expect(store()).toMatchObject({ failedCount: 1, partialSuccess: true })
    await run(2)
    expect(store().generatedImages.map((i) => i.id)).toEqual(['job-2-0', 'job-2-1'])
    expect(store()).toMatchObject({ failedIndices: [], failedCount: 0, partialSuccess: false })
  })

  it('Cancel before the job id arrives frees the wizard and cancels the job once it is known', async () => {
    const done = store().generate()
    await flush()
    await store().cancelGeneration()
    expect(store()).toMatchObject({ isGenerating: false, currentStep: 'configure' })

    starts[0].answer()
    await expect(done).resolves.toBeNull()
    // Quietly: the user already cancelled, so "job not found" is not news.
    expect(api.cancelPhotoshootJob).toHaveBeenCalledWith('job-1', skipToast)
    expect(api.subscribeToPhotoshootEvents).not.toHaveBeenCalled()
    expect(store()).toMatchObject({ isGenerating: false, jobId: '', error: null })
  })

  it('a cancelled run whose start answers late leaves the next run connected', async () => {
    const first = store().generate()
    await flush()
    await store().cancelGeneration()
    const second = store().generate()
    await flush()
    starts[1].answer()
    await flush()
    starts[0].answer()
    await first

    const send = streams.get('job-2')
    expect(send).toBeDefined()
    // Cancel must still be able to settle the second run.
    await store().cancelGeneration()
    await expect(second).resolves.toBeNull()
  })

  it('a slow Cancel of a finished run does not touch the next run', async () => {
    let answerCancel!: () => void
    vi.mocked(api.cancelPhotoshootJob).mockReturnValueOnce(new Promise((resolve) => (answerCancel = () => resolve(undefined))))
    const first = store().generate()
    await flush()
    starts[0].answer()
    await flush()
    const cancelling = store().cancelGeneration()
    streams.get('job-1')!({ type: 'job_complete', data: {} })
    await first

    prepare(1)
    const second = store().generate()
    await flush()
    starts[1].answer()
    await flush()
    answerCancel()
    await cancelling

    expect(store()).toMatchObject({ isGenerating: true, jobId: 'job-2' })
    streams.get('job-2')!({ type: 'image_complete', data: image('job-2', 0) })
    streams.get('job-2')!({ type: 'job_complete', data: {} })
    await expect(second).resolves.toHaveLength(1)
  })

  it('a start that fails after Cancel shows no error', async () => {
    const done = store().generate()
    await flush()
    await store().cancelGeneration()
    starts[0].fail()
    await done
    expect(store()).toMatchObject({ error: null, currentStep: 'configure' })
  })

  it('a status poll that answers after Cancel does not finish the run', async () => {
    let answer!: (value: never) => void
    vi.mocked(api.getPhotoshootJobStatus).mockReturnValueOnce(new Promise((resolve) => (answer = resolve)))
    vi.mocked(api.subscribeToPhotoshootEvents).mockImplementationOnce(((_j: string, _m: Send, onError: () => void) => {
      setTimeout(onError, 0)
      return () => undefined
    }) as never)
    const done = store().generate()
    await flush()
    starts[0].answer()
    await flush()
    await flush()
    await store().cancelGeneration()
    answer({ status: 'complete', images: [image('job-1', 0)], failed_indices: [], total_count: 1, generated_count: 1 } as never)
    await done
    await flush()
    expect(store()).toMatchObject({ currentStep: 'configure', generatedImages: [] })
  })

  it('retry fills its slot without undoing newer state, and refreshes usage', async () => {
    await run(3, [1, 2])
    vi.mocked(invalidateUsageCache).mockClear()
    let answer!: (value: never) => void
    vi.mocked(api.getPhotoshootJobStatus).mockReturnValue(new Promise((resolve) => (answer = resolve)))
    const retry = store().retryFailedSlot(1)
    await flush()
    starts[1].answer()
    await flush()
    expect(invalidateUsageCache).toHaveBeenCalledTimes(1)
    usePhotoshootStore.setState({ failedIndices: [1] }) // slot 2 was filled meanwhile
    answer({ status: 'complete', images: [image('job-2', 0)], failed_indices: [] } as never)
    await retry
    expect(store().generatedImages.map((i) => i.index)).toEqual([0, 1])
    expect(store().failedIndices).toEqual([])
  })

  it('a retry that finishes after New leaves the wizard empty and cancels its job', async () => {
    await run(2, [1])
    let answer!: (value: never) => void
    vi.mocked(api.getPhotoshootJobStatus).mockReturnValue(new Promise((resolve) => (answer = resolve)))
    const retry = store().retryFailedSlot(1)
    await flush()
    starts[1].answer()
    await flush()
    store().reset()
    answer({ status: 'complete', images: [image('job-2', 0)], failed_indices: [] } as never)
    await retry
    expect(store()).toMatchObject({ generatedImages: [], currentStep: 'upload', retryingFailedIndex: null })
    expect(api.cancelPhotoshootJob).toHaveBeenCalledWith('job-2', skipToast)
  })

  it('property: only the latest run writes images, and every abandoned job is cancelled', async () => {
    const step = fc.constantFrom('generate', 'answer', 'image', 'cancel', 'reset')
    await fc.assert(
      fc.asyncProperty(fc.array(step, { maxLength: 14 }), async (steps) => {
        starts.length = 0
        streams.clear()
        vi.mocked(api.cancelPhotoshootJob).mockClear()
        store().reset()
        prepare(5)
        const started: Array<{ job: string; answered: boolean; cancelled: boolean }> = []
        let live: (typeof started)[number] | null = null
        let images = 0
        for (const name of steps) {
          if (name === 'generate' && !live) {
            prepare(5)
            void store().generate()
            await flush()
            live = { job: starts[starts.length - 1].job, answered: false, cancelled: false }
            started.push(live)
            images = 0
          } else if (name === 'answer') {
            const i = started.findIndex((s) => !s.answered)
            if (i >= 0) {
              started[i].answered = true
              starts[i].answer()
              await flush()
            }
          } else if (name === 'image' && live?.answered && images < 5) {
            streams.get(live.job)!({ type: 'image_complete', data: image(live.job, images) })
            images += 1
          } else if (name === 'cancel' && live) {
            live.cancelled = true
            live = null
            await store().cancelGeneration()
          } else if (name === 'reset') {
            // Reset keeps an already known server job running, as before.
            if (live && !live.answered) live.cancelled = true
            live = null
            images = 0
            store().reset()
          }
          expect(store().isGenerating).toBe(live !== null)
          expect(store().generatedImages).toHaveLength(images)
          if (live) expect(store().generatedImages.every((i) => i.id.startsWith(`${live!.job}-`))).toBe(true)
        }
        const cancelledJobs = vi.mocked(api.cancelPhotoshootJob).mock.calls.map(([job]) => job)
        expect(new Set(cancelledJobs)).toEqual(
          new Set(started.filter((s) => s.cancelled && s.answered).map((s) => s.job)),
        )
      }),
      { numRuns: 60 },
    )
  })
})
