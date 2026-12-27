import { describe, expect, it } from 'vitest'

import { can } from './permissions'

/**
 * Vocabulary must match `backend/app/core/permissions.py` EXACTLY
 * (endpoint → permission map, surfaced via GET /api/v1/admin/me).
 */
describe('can', () => {
  it('treats * as granting everything', () => {
    expect(can(['*'], 'users.write')).toBe(true)
    expect(can(['*'], ['audit.read', 'storage.cleanup'])).toBe(true)
  })

  it('checks single permissions', () => {
    expect(can(['users.read', 'audit.read'], 'users.read')).toBe(true)
    expect(can(['audit.read'], 'users.read')).toBe(false)
  })

  it('checks any-of lists', () => {
    expect(can(['audit.read'], ['users.read', 'audit.read'])).toBe(true)
    expect(can(['storage.cleanup'], ['users.read', 'audit.read'])).toBe(false)
  })

  it('handles null/empty permission lists', () => {
    expect(can(null, 'users.read')).toBe(false)
    expect(can(undefined, 'users.read')).toBe(false)
    expect(can([], 'users.read')).toBe(false)
  })
})
