import { useQuery } from '@tanstack/react-query'

import { apiGet } from '@/shared/api/client'
import type { components } from '@/shared/api/schema'
import { usePermission } from '@/shared/hooks/usePermission'
import { QUERY_STALE_TIMES } from '@/shared/lib/constants'

export const OPS_HEALTH_KEY = ['ops', 'health'] as const

/**
 * GET /api/v1/admin/ops/health, polled every 60s. The Topbar pill and the
 * dashboard's health card share this query.
 */
export function useOpsHealthQuery() {
  const { can } = usePermission()
  return useQuery({
    queryKey: OPS_HEALTH_KEY,
    queryFn: () =>
      apiGet<components['schemas']['AdminOpsHealthResponse']>('/api/v1/admin/ops/health'),
    refetchInterval: 60_000,
    staleTime: QUERY_STALE_TIMES.lists,
    retry: 1,
    // Critical list: refetch when the tab regains focus (spec §6)
    refetchOnWindowFocus: true,
    // The endpoint requires ops.read — roles without it must never poll (a
    // permanent 403 would render a red "Down" pill).
    enabled: can('ops.read'),
  })
}
