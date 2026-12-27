import { useQuery } from '@tanstack/react-query'

import { apiDelete, apiGet } from '@/shared/api/client'
import type { components } from '@/shared/api/schema'
import { QUERY_STALE_TIMES } from '@/shared/lib/constants'

/**
 * Ops feature API — temp-storage inventory/cleanup.
 *
 *   GET    /api/v1/admin/ops/storage     → AdminStorageResponse
 *   DELETE /api/v1/admin/ops/storage/temp → AdminStorageCleanupResponse
 */

export type AdminStorageResponse = components['schemas']['AdminStorageResponse']
export type AdminStorageCleanupResponse = components['schemas']['AdminStorageCleanupResponse'] & {
  /** Files storage refused to delete; null or missing when the server cannot tell. */
  failed?: number | null
  /** True when the bucket holds files that the scan did not reach. */
  scan_truncated?: boolean | null
}

export const opsKeys = {
  storage: ['ops', 'storage'] as const,
}

export function fetchStorageInventory(): Promise<AdminStorageResponse> {
  return apiGet<AdminStorageResponse>('/api/v1/admin/ops/storage')
}

export function useStorageQuery() {
  return useQuery({
    queryKey: opsKeys.storage,
    queryFn: fetchStorageInventory,
    staleTime: QUERY_STALE_TIMES.lists,
  })
}

export function cleanupTempObjects(): Promise<AdminStorageCleanupResponse> {
  return apiDelete('/api/v1/admin/ops/storage/temp')
}
