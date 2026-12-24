import { useCallback } from 'react'

import { can } from '@/shared/lib/permissions'
import { useSessionStore } from '@/shared/stores/sessionStore'

/** Checks one (or any-of) permissions against the live `/admin/me` list. */
export function usePermission(): { can: (required: string | readonly string[]) => boolean } {
  const permissions = useSessionStore((state) => state.permissions)
  return {
    can: useCallback(
      (required: string | readonly string[]) => can(permissions, required),
      [permissions],
    ),
  }
}
