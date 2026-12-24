/** The next account in the same tab must find nothing of the previous one. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import MockAdapter from 'axios-mock-adapter'

vi.mock('@/api/photoshoot', () => ({
  getPhotoshootUsage: vi.fn(),
  startPhotoshootJob: vi.fn(),
  getPhotoshootJobStatus: vi.fn(),
  cancelPhotoshootJob: vi.fn(),
  subscribeToPhotoshootEvents: vi.fn(),
}))
vi.mock('@/api/outfits', () => ({
  createOutfit: vi.fn(),
  duplicateOutfit: vi.fn(),
  uploadOutfitImage: vi.fn(),
}))
vi.mock('@/api/subscription', () => ({
  createCheckoutSession: vi.fn(),
  createPortalSession: vi.fn(),
  validatePromoCode: vi.fn(),
}))
vi.mock('@/api/socialImport', () => ({
  API_BASE_URL: '',
  cancelSocialImportJob: vi.fn(),
  createSocialImportSSEConnection: vi.fn(() => () => {}),
  getSocialImportStatus: vi.fn(),
  startSocialImportJob: vi.fn(),
}))
vi.mock('@/api/ai', () => ({ generateOutfit: vi.fn() }))
vi.mock('@/api/batch', () => ({ cancelBatchJob: vi.fn() }))
vi.mock('@/lib/replayable-preview', () => ({ fileToReplayablePreview: vi.fn(async () => 'data:,') }))
vi.mock('@/lib/analytics', () => ({
  ensureSessionRecording: vi.fn(), setPersonProperties: vi.fn(), trackEvent: vi.fn(),
}))

import { generateOutfit } from '@/api/ai'
import { apiClient } from '@/api/client'
import * as outfitsApi from '@/api/outfits'
import * as photoshootApi from '@/api/photoshoot'
import {
  createSocialImportSSEConnection,
  getSocialImportStatus,
  startSocialImportJob,
} from '@/api/socialImport'
import { createCheckoutSession, createPortalSession, validatePromoCode } from '@/api/subscription'
import { useSocialImportQueue } from '@/hooks/useSocialImportQueue'
import { getActiveSocialImport, setActiveSocialImport } from '@/lib/active-social-import'
import { forceLogout, resetForcedLogoutFlag, setTokens } from '@/lib/auth'
import { createOutfitFromSavedItems } from '@/lib/outfit-from-upload'
import { __requestCacheInternals, request } from '@/lib/requestCache'
import { useAuthStore } from '../authStore'
import { useBatchExtractionStore } from '../batchExtractionStore'
import { useJobUiStore } from '../jobUiStore'
import { useOutfitStore } from '../outfitStore'
import { usePhotoshootStore } from '../photoshootStore'
import { useSubscriptionStore } from '../subscriptionStore'
import { useUpgradePromptStore } from '../upgradePromptStore'
import { useClosetStore } from '../wardrobeStore'

const stores = {
  authStore: useAuthStore,
  batchExtractionStore: useBatchExtractionStore,
  jobUiStore: useJobUiStore,
  outfitStore: useOutfitStore,
  photoshootStore: usePhotoshootStore,
  subscriptionStore: useSubscriptionStore,
  upgradePromptStore: useUpgradePromptStore,
  wardrobeStore: useClosetStore,
}
/** The language belongs to the device; I18nProvider drops the account's own choice. */
const HOLDS_NO_USER_DATA = ['localeStore']

/** Data fields only: request counters may move, actions never do. */
const dataOf = (store: { getState: () => object }) =>
  Object.fromEntries(
    Object.entries(store.getState()).filter(([k, v]) => typeof v !== 'function' && !k.endsWith('Epoch')),
  )
const pristine = Object.fromEntries(Object.entries(stores).map(([name, store]) => [name, dataOf(store)]))

const look = { id: 'o1', name: 'Date night', item_ids: ['i1'], images: [], tags: [] } as never
const SUPABASE_KEY = 'sb-abcdef-auth-token'
let api: MockAdapter

function seed() {
  setTokens({ access_token: 'h.e30.s', refresh_token: 'r' })
  localStorage.setItem('fitcheck_user', '{"id":"u1"}')
  localStorage.setItem(SUPABASE_KEY, '{"user":{"email":"person@example.com"}}')
  localStorage.setItem('fitcheck.socialImport.activeJobId', 'job-9')
  useAuthStore.setState({ user: { id: 'u1' } as never, isAuthenticated: true, error: 'x' })
  useBatchExtractionStore.setState({ step: 'review', jobId: 'b1', images: [{ previewUrl: 'blob:x' }] as never })
  useJobUiStore.getState().setJob({ id: 'outfit-generate', label: 'Generating look · Date night', isActive: true })
  useOutfitStore.setState({
    outfits: [look], selectedOutfit: look, selectedOutfits: new Set(['o1']), creationItems: new Set(['i1']),
    creationName: 'Date night', previewStatus: 'ready', previewImageDataUrl: 'data:me', previewSourceKey: 'k',
    generatingOutfits: new Map([['o1', { status: 'failed', error: 'x' }]]), totalOutfits: 1, error: { message: 'x' },
    generatedImageUrl: 'me.png',
  })
  usePhotoshootStore.setState({
    currentStep: 'results', photos: [new File(['me'], 'me.png')], customPrompt: 'me at the beach',
    generatedImages: [{ id: 'g', index: 0, image_url: 'me.png' }], sessionId: 's', jobId: 'j',
    usage: { remaining: 3 } as never, photoPreviewUrls: ['data:me'], failedIndices: [1], failedCount: 1, error: 'x',
  })
  useSubscriptionStore.setState({ subscription: { plan_type: 'pro_monthly' } as never, usage: {} as never, error: 'x' })
  useUpgradePromptStore.getState().open('rate_limit', 'You used all your looks')
  useClosetStore.setState({
    items: [{ id: 'i1' }] as never, filteredItems: [{ id: 'i1' }] as never, selectedItem: { id: 'i1' } as never,
    selectedItems: new Set(['i1']), totalItems: 1, hasLoaded: true,
  })
}

const signOuts: Array<[string, () => void | Promise<void>]> = [
  ['logout', () => useAuthStore.getState().logout()],
  ['a forced logout', () => forceLogout()],
]

beforeEach(() => {
  vi.stubEnv('VITE_SUPABASE_URL', 'https://abcdef.supabase.co')
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.spyOn(console, 'warn').mockImplementation(() => {})
  localStorage.clear()
  window.location.hash = ''
  resetForcedLogoutFlag()
  api = new MockAdapter(apiClient)
  api.onPost('/api/v1/auth/logout').reply(200, {})
  URL.revokeObjectURL = vi.fn()
  vi.mocked(photoshootApi.getPhotoshootUsage).mockResolvedValue({ remaining: 99 } as never)
})

afterEach(() => {
  api.restore()
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
})

it('covers every store', () => {
  const files = Object.keys(import.meta.glob('../*Store.ts')).map((path) => path.slice(3, -3))
  expect(files.sort()).toEqual([...Object.keys(stores), ...HOLDS_NO_USER_DATA].sort())
})

describe.each(signOuts)('%s', (_name, signOut) => {
  it('empties every store, the request cache and the stored session', async () => {
    seed()
    await request('items:list:u1', async () => ['mine'])
    void request('items:detail:u1', () => new Promise(() => {}))

    await signOut()
    await new Promise((resolve) => setTimeout(resolve, 0))

    for (const [name, store] of Object.entries(stores)) {
      const { hasHydrated: _runtime, ...left } = dataOf(store)
      const { hasHydrated: _same, ...clean } = pristine[name]
      expect({ [name]: left }).toEqual({ [name]: clean })
    }
    expect(photoshootApi.getPhotoshootUsage).not.toHaveBeenCalled()
    expect(__requestCacheInternals.inFlightCount() + __requestCacheInternals.cachedCount()).toBe(0)
    for (const key of ['fitcheck_auth_tokens', 'fitcheck_user', 'fitcheck.socialImport.activeJobId', SUPABASE_KEY]) {
      expect(localStorage.getItem(key)).toBeNull()
    }
    expect(localStorage.getItem('fitcheck-auth-storage') ?? '').not.toContain('u1')
  })

  const late: Array<[string, () => { finish: () => (() => void) | undefined; done: Promise<unknown> }]> = [
    ['a photoshoot allowance that fails', () => {
      let finish: (() => void) | undefined
      vi.mocked(photoshootApi.getPhotoshootUsage).mockReturnValue(
        new Promise((_r, reject) => (finish = () => reject(new Error('offline')))),
      )
      return { finish: () => finish, done: usePhotoshootStore.getState().fetchUsage() }
    }],
    ['an outfit preview', () => {
      let finish: (() => void) | undefined
      vi.mocked(generateOutfit).mockReturnValue(new Promise((r) => (finish = () => r({ image_url: 'me.png' } as never))))
      return { finish: () => finish, done: useOutfitStore.getState().generateOutfitPreview([{ name: 'Shirt' } as never]) }
    }],
    ['a failing outfit preview', () => {
      let finish: (() => void) | undefined
      vi.mocked(generateOutfit).mockReturnValue(new Promise((r) => (finish = () => r({} as never))))
      return { finish: () => finish, done: useOutfitStore.getState().generateOutfitPreview([{ name: 'Shirt' } as never]) }
    }],
    ['a duplicated outfit', () => {
      let finish: (() => void) | undefined
      vi.mocked(outfitsApi.duplicateOutfit).mockReturnValue(new Promise((r) => (finish = () => r(look))))
      return { finish: () => finish, done: useOutfitStore.getState().duplicateOutfit('o1') }
    }],
    ['a saved draft', () => {
      let finish: (() => void) | undefined
      vi.mocked(outfitsApi.createOutfit).mockReturnValue(new Promise((r) => (finish = () => r(look))))
      useOutfitStore.setState({ previewStatus: 'idle' })
      return { finish: () => finish, done: useOutfitStore.getState().saveOutfitFromDraft() }
    }],
    ['an outfit from an upload', () => {
      let finish: (() => void) | undefined
      vi.mocked(outfitsApi.createOutfit).mockReturnValue(new Promise((r) => (finish = () => r(look))))
      return { finish: () => finish, done: createOutfitFromSavedItems([{ id: 'i1', category: 'tops' } as never]) }
    }],
    ['a promo check', () => {
      let finish: (() => void) | undefined
      vi.mocked(validatePromoCode).mockReturnValue(new Promise((r) => (finish = () => r({ valid: true } as never))))
      return { finish: () => finish, done: useSubscriptionStore.getState().validatePromo('X') }
    }],
    // jsdom follows a hash link, so a redirect shows in the address.
    ['a checkout', () => {
      let finish: (() => void) | undefined
      vi.mocked(createCheckoutSession).mockReturnValue(
        new Promise((r) => (finish = () => r({ checkout_url: '#stripe' } as never))),
      )
      return { finish: () => finish, done: useSubscriptionStore.getState().startCheckout('pro_monthly') }
    }],
    ['a checkout that only changes the plan', () => {
      let finish: (() => void) | undefined
      vi.mocked(createCheckoutSession).mockReturnValue(
        new Promise((r) => (finish = () => r({ updated: true } as never))),
      )
      return { finish: () => finish, done: useSubscriptionStore.getState().startCheckout('pro_monthly') }
    }],
    ['the billing portal', () => {
      let finish: (() => void) | undefined
      vi.mocked(createPortalSession).mockReturnValue(
        new Promise((r) => (finish = () => r({ portal_url: '#stripe' } as never))),
      )
      return { finish: () => finish, done: useSubscriptionStore.getState().openBillingPortal() }
    }],
    ['a photoshoot allowance', () => {
      let finish: (() => void) | undefined
      vi.mocked(photoshootApi.getPhotoshootUsage).mockReturnValue(
        new Promise((r) => (finish = () => r({ remaining: 3 } as never))),
      )
      return { finish: () => finish, done: usePhotoshootStore.getState().fetchUsage() }
    }],
    ['a photoshoot start', () => {
      let finish: (() => void) | undefined
      vi.mocked(photoshootApi.startPhotoshootJob).mockImplementation(
        () => new Promise((r) => (finish = () => r({ job_id: 'j2' } as never))),
      )
      usePhotoshootStore.setState({ currentStep: 'configure', numImages: 1, usage: { remaining: 3 } as never })
      return { finish: () => finish, done: usePhotoshootStore.getState().generate() }
    }],
  ]
  it.each(late)('ignores %s that answers afterwards', async (_what, start) => {
    seed()
    const { finish, done } = start()
    await vi.waitFor(() => expect(finish()).toBeDefined())
    await signOut()
    finish()!()
    await done.catch(() => {})
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(dataOf(useOutfitStore)).toEqual(pristine.outfitStore)
    expect(dataOf(usePhotoshootStore)).toEqual(pristine.photoshootStore)
    expect(dataOf(useSubscriptionStore)).toEqual(pristine.subscriptionStore)
    expect(useJobUiStore.getState().job).toBeNull()
    expect(window.location.hash).toBe('')
    // It would go out signed out, or as the next account.
    expect(photoshootApi.cancelPhotoshootJob).not.toHaveBeenCalled()
  })

  // The next account already has an import of its own; the late answer may not touch it.
  const job = { id: 'job-A', status: 'paused_rate_limited' } as never
  it.each([
    ['the start of a social import', (answer: Promise<never>) => {
      vi.mocked(startSocialImportJob).mockReturnValue(answer)
      return (queue: ReturnType<typeof useSocialImportQueue>) => queue.startJob('https://instagram.com/me')
    }, () => ({ job_id: 'job-A' }) as never],
    ['the first status of a social import', (answer: Promise<never>) => {
      vi.mocked(startSocialImportJob).mockResolvedValue({ job_id: 'job-A' } as never)
      vi.mocked(getSocialImportStatus).mockReturnValue(answer)
      return (queue: ReturnType<typeof useSocialImportQueue>) => queue.startJob('https://instagram.com/me')
    }, () => job],
    ['a resumed social import', (answer: Promise<never>) => {
      setActiveSocialImport('job-A')
      vi.mocked(getSocialImportStatus).mockReturnValue(answer)
      return async () => {}
    }, () => job],
    ['a resumed social import that is gone', (answer: Promise<never>) => {
      setActiveSocialImport('job-A')
      vi.mocked(getSocialImportStatus).mockReturnValue(answer)
      return async () => {}
    }, () => { throw Object.assign(new Error('gone'), { status: 404 }) }],
  ])('ignores %s that answers afterwards', async (_what, prepare, result) => {
    vi.mocked(getSocialImportStatus).mockResolvedValue(job)
    vi.mocked(createSocialImportSSEConnection).mockClear()
    let answer!: () => void
    const run = prepare(new Promise<void>((resolve) => (answer = resolve)).then(result))
    const { result: queue, unmount } = renderHook(() => useSocialImportQueue())
    let done!: Promise<void>
    await act(async () => void (done = run(queue.current)))

    await signOut()
    unmount()
    setActiveSocialImport('job-B')
    answer()
    await done
    await new Promise((resolve) => setTimeout(resolve, 0))

    expect(getActiveSocialImport()).toBe('job-B')
    expect(createSocialImportSSEConnection).not.toHaveBeenCalled()
    expect(dataOf(useUpgradePromptStore)).toEqual(pristine.upgradePromptStore)
  })
})
