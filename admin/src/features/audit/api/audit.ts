import { apiGet } from '@/shared/api/client'
import type { PageResponse_AdminAuditEventItem_ } from '@/shared/api/schemaTypes'
import type { TableStateParams } from '@/shared/hooks/useTableState'

/**
 * Audit trail API (spec §4):
 *
 *   GET /api/v1/admin/audit?actor_id=&action=&entity_type=&entity_id=&from=&to=&page=&page_size=&sort_dir=
 *   → PageResponse[AdminAuditEventItem]
 *
 * Verified against the generated schema: the backend exposes actor_id /
 * action / entity_type / entity_id / from / to (datetime aliases) / page /
 * page_size / sort_dir. There is NO free-text `q` param — the page's search
 * box therefore filters the current page client-side (documented in the
 * page) while every select here maps to a real server filter.
 */

export const auditKeys = {
  all: ['audit'] as const,
}

const SERVER_FILTER_KEYS = ['actor_id', 'action', 'entity_type', 'from', 'to'] as const

/**
 * A date input means the whole (UTC) day, but the backend may read a bare
 * date as its midnight, so `to` carries the last moment of that day.
 */
function endOfDay(to: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(to) ? `${to}T23:59:59.999999Z` : to
}

export function listAudit(params: TableStateParams): Promise<PageResponse_AdminAuditEventItem_> {
  const search = new URLSearchParams({
    page: String(params.page),
    page_size: String(params.page_size),
  })
  if (params.sort_dir) search.set('sort_dir', params.sort_dir)
  for (const key of SERVER_FILTER_KEYS) {
    const value = params.filters[key]
    if (value) search.set(key, key === 'to' ? endOfDay(value) : value)
  }
  return apiGet<PageResponse_AdminAuditEventItem_>(`/api/v1/admin/audit?${search.toString()}`)
}
