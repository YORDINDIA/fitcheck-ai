import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { IDLE_CHECK_INTERVAL_MS, IDLE_TIMEOUT_MS, IDLE_WARNING_MS } from '@/shared/lib/constants'
import { useSessionStore } from '@/shared/stores/sessionStore'

/**
 * Admin idle-session UX (spec §4): toast warning at 25min of each idle
 * period, the store hard-logs out at 30min (see sessionStore's idle
 * watcher), and this provider navigates to /login?reason=idle when that
 * happens. Mounted in RootLayout so it only runs inside the authenticated
 * shell.
 */
export function SessionTimeoutProvider() {
  const { t } = useTranslation('auth')
  const navigate = useNavigate()
  const status = useSessionStore((state) => state.status)

  useEffect(() => {
    if (status !== 'authed') return
    let warned = false
    const interval = setInterval(() => {
      const idleMs = Date.now() - useSessionStore.getState().idleSince
      const shouldWarn = idleMs >= IDLE_WARNING_MS && idleMs < IDLE_TIMEOUT_MS
      if (shouldWarn && !warned) {
        toast.warning(t('session.warningTitle'), {
          description: t('session.warningMessage'),
        })
      }
      warned = shouldWarn
    }, IDLE_CHECK_INTERVAL_MS)
    return () => clearInterval(interval)
  }, [status, t])

  // Navigate when the store's idle watcher logs the session out.
  useEffect(() => {
    const unsubscribe = useSessionStore.subscribe((state, previous) => {
      if (
        previous.status === 'authed' &&
        state.status === 'anon' &&
        state.lastLogoutReason === 'idle'
      ) {
        void navigate('/login?reason=idle', { replace: true })
      }
    })
    return unsubscribe
  }, [navigate])

  return null
}
