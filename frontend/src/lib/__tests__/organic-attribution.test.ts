import { beforeEach, describe, expect, it } from 'vitest'

import {
  captureOrganicAttribution,
  clearOrganicAttribution,
  getOrganicAttribution,
} from '../organic-attribution'

describe('organic attribution', () => {
  beforeEach(() => {
    localStorage.clear()
    window.history.replaceState({}, '', '/features?utm_source=google&utm_medium=organic')
    Object.defineProperty(document, 'referrer', { configurable: true, value: 'https://www.google.com/search?q=closet' })
  })

  it('stores first-touch path, campaign values, and referrer host', () => {
    captureOrganicAttribution()

    expect(getOrganicAttribution()).toEqual({
      landing_path: '/features',
      referrer_host: 'www.google.com',
      utm_source: 'google',
      utm_medium: 'organic',
    })
  })

  it('keeps the original touch when a later page has new query parameters', () => {
    captureOrganicAttribution()
    window.history.replaceState({}, '', '/auth/register?utm_source=newsletter&utm_campaign=launch')
    captureOrganicAttribution()

    expect(getOrganicAttribution()?.landing_path).toBe('/features')
    expect(getOrganicAttribution()?.utm_source).toBe('google')
    expect(getOrganicAttribution()?.utm_campaign).toBe('launch')
  })

  it('clears stored attribution after signup', () => {
    captureOrganicAttribution()
    clearOrganicAttribution()

    expect(getOrganicAttribution()).toBeUndefined()
  })
})
