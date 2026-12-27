import { useTranslation } from 'react-i18next'

import { useOpsHealthQuery } from '@/shared/hooks/useOpsHealthQuery'
import { usePermission } from '@/shared/hooks/usePermission'
import { cn } from '@/shared/lib/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/shared/ui/tooltip'

/** Pill per backend status; anything else is unknown, never operational. */
const PILLS = {
  healthy: { dot: 'bg-success-deep', labelKey: 'deployment.operational' },
  degraded: { dot: 'bg-warning-deep', labelKey: 'deployment.degraded' },
  down: { dot: 'bg-destructive', labelKey: 'deployment.down' },
  unknown: { dot: 'bg-ash', labelKey: 'deployment.unknown' },
} as const

function pillFor(status: string | undefined): (typeof PILLS)[keyof typeof PILLS] {
  switch (status) {
    case 'healthy':
    case 'degraded':
    case 'down':
      return PILLS[status]
    default:
      return PILLS.unknown
  }
}

/**
 * Deployment status pill — polls GET /api/v1/admin/ops/health every 60s
 * (spec §4). Green/amber/red dot + short label.
 *
 * The endpoint requires ops.read; roles without it get nothing (no polling,
 * no permanent-403 red "Down" pill).
 */
export function DeploymentStatus() {
  const { t } = useTranslation('layout')
  const { can } = usePermission()
  const canReadOps = can('ops.read')
  const { data, isError } = useOpsHealthQuery()

  if (!canReadOps) return null

  const { dot, labelKey } = isError ? PILLS.down : pillFor(data?.status)

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-border px-2.5 py-1.5 text-xs font-medium text-muted-foreground">
          <span className={cn('size-2 rounded-full', dot)} aria-hidden="true" />
          {/* Text label hidden below `sm` — icon + dot only at 320px (tooltip
              still carries the full label on hover/focus). */}
          <span className="hidden sm:inline">{t(labelKey)}</span>
        </span>
      </TooltipTrigger>
      <TooltipContent>{t(labelKey)}</TooltipContent>
    </Tooltip>
  )
}
