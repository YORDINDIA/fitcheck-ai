import { transferableAbortController } from 'node:util'

import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { afterAll, afterEach, beforeAll, expect, vi } from 'vitest'
import * as axeMatchers from 'vitest-axe/matchers'

import '@/shared/i18n'
import { clearTokens } from '@/shared/api/tokens'
import { server } from '@/test/msw/server'
import { sharedTestQueryClient } from '@/test/utils'

/**
 * Vitest setup (jsdom): deterministic timezone, browser-API polyfills,
 * MSW lifecycle, per-test state isolation, and the vitest-axe matcher
 * (`expect(container).toHaveNoViolations()` — WCAG 2.1 AA, spec §10).
 */

// axe-core checks require CSS cascade info; jsdom supports getComputedStyle.
expect.extend(axeMatchers)

// findBy and waitFor give up after 1 s by default. Lazy chunks can take longer
// on a busy machine.
configure({ asyncUtilTimeout: 5000 })

// Deterministic date formatters: run tests in UTC.
process.env.TZ = 'UTC'

// Node 25/26 exposes an experimental `localStorage` getter on `globalThis`
// that returns undefined unless `--localstorage-file` is passed. Keep the
// normal test command deterministic with an in-memory Storage implementation.
function createMemoryStorage(): Storage {
  const store = new Map<string, string>()
  return {
    get length() {
      return store.size
    },
    clear() {
      store.clear()
    },
    getItem(key: string) {
      return store.has(key) ? (store.get(key) ?? null) : null
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null
    },
    removeItem(key: string) {
      store.delete(key)
    },
    setItem(key: string, value: string) {
      store.set(key, String(value))
    },
  }
}

for (const key of ['localStorage', 'sessionStorage'] as const) {
  let existing: unknown
  try {
    existing = globalThis[key]
  } catch {
    existing = undefined
  }
  if (!existing || typeof (existing as Storage).getItem !== 'function') {
    Object.defineProperty(globalThis, key, {
      value: createMemoryStorage(),
      configurable: true,
      writable: true,
    })
  }
}

// React Router's data router constructs a Request for every navigation.
// jsdom installs DOM-realm AbortController/AbortSignal, but Node's native
// Request (undici) rejects that realm's signals — including ones from
// `AbortSignal.timeout()` / `AbortSignal.abort()`. Grab the Node-realm
// classes through node:util so both creation paths and `instanceof` checks
// stay consistent with undici.
const seedController = transferableAbortController()
const NodeAbortController =
  seedController.constructor as typeof AbortController
const NodeAbortSignal = seedController.signal.constructor as typeof AbortSignal
vi.stubGlobal('AbortController', NodeAbortController)
vi.stubGlobal('AbortSignal', NodeAbortSignal)

// matchMedia — used by next-themes and sonner. Stubbed via stubGlobal so
// `restoreMocks: true` (which resets vi.fn implementations before each test)
// cannot detach it.
vi.stubGlobal(
  'matchMedia',
  (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }),
)

// ResizeObserver — used by recharts' ResponsiveContainer (MetricCard sparkline).
class ResizeObserverMock {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
vi.stubGlobal('ResizeObserver', ResizeObserverMock)

// jsdom does not implement pointer capture / scrollIntoView; Radix UI
// (Select, DropdownMenu, Command) calls these in its pointer and open
// handlers, which crashes those interactions (and their tests) without
// shims.
if (typeof Element !== 'undefined') {
  if (!Element.prototype.hasPointerCapture) {
    Element.prototype.hasPointerCapture = () => false
  }
  if (!Element.prototype.releasePointerCapture) {
    Element.prototype.releasePointerCapture = () => undefined
  }
  if (!Element.prototype.setPointerCapture) {
    Element.prototype.setPointerCapture = () => undefined
  }
  if (!Element.prototype.scrollIntoView) {
    Element.prototype.scrollIntoView = () => undefined
  }
}

beforeAll(() => {
  server.listen({ onUnhandledRequest: 'error' })
})

afterEach(async () => {
  cleanup()
  server.resetHandlers()
  sharedTestQueryClient.clear()
  localStorage.clear()
  clearTokens()
  // Lazy import: sessionStore pulls in @/shared/lib/supabase, and test files
  // that mock that module register their vi.mock during their own import
  // phase. An eager import here would load the real module before those
  // mocks register and permanently bind the store to it.
  const { useSessionStore } = await import('@/shared/stores/sessionStore')
  useSessionStore.setState({
    status: 'loading',
    user: null,
    role: null,
    permissions: [],
    permissionDenied: false,
    error: null,
    idleSince: Date.now(),
    lastLogoutReason: null,
  })
})

afterAll(() => {
  server.close()
  vi.unstubAllGlobals()
})
