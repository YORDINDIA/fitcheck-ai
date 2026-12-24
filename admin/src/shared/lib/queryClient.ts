import { QueryClient } from '@tanstack/react-query'

import { QUERY_RETRY, QUERY_STALE_TIMES } from '@/shared/lib/constants'

/**
 * The app's query cache (spec §6). Query defaults: 30s staleness for lists,
 * retry 2 on GET (idempotent), never auto-retry mutations, no window-focus
 * refetch except critical lists (ops health overrides it per-query). The
 * session store empties it whenever the signed-in admin changes.
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: QUERY_STALE_TIMES.lists,
      retry: QUERY_RETRY.get,
      refetchOnWindowFocus: false,
    },
    mutations: {
      retry: QUERY_RETRY.mutations,
    },
  },
})
