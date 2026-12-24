import type { AxiosRequestConfig } from 'axios'

import { skipToast } from '@/api/client'
import { logger } from '@/lib/logger'

/**
 * Stop a server job that nobody is waiting for any more, so it stops using
 * quota; typically one cancelled before the server had answered with its id.
 * After a sign-out the request would go out signed out, or as the next account.
 */
export function abandonJob(
  cancelJob: (jobId: string, config?: AxiosRequestConfig) => Promise<void>,
  jobId: string,
  isSignedOut: () => boolean
): void {
  if (isSignedOut()) return
  cancelJob(jobId, skipToast).catch((error) => logger.warn('Failed to cancel an abandoned job:', error))
}
