import { apiPost } from '@/shared/api/client'

export function markIapRefunded(txnId: string): Promise<Record<string, unknown>> {
  return apiPost<Record<string, unknown>>(
    `/api/v1/admin/iap/transactions/${encodeURIComponent(txnId)}/mark-refunded`,
  )
}
