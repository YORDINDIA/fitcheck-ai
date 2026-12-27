import { QueryClientProvider } from '@tanstack/react-query'
import { ThemeProvider } from 'next-themes'
import { RouterProvider } from 'react-router-dom'

import { createAppRouter } from '@/routes'
import { STORAGE_KEYS } from '@/shared/lib/constants'
import { queryClient } from '@/shared/lib/queryClient'
import { Toaster } from '@/shared/ui/sonner'
import { TooltipProvider } from '@/shared/ui/tooltip'

const router = createAppRouter()

/** App providers (spec §6). */
export function Providers() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider
        attribute="class"
        defaultTheme="light"
        enableSystem
        storageKey={STORAGE_KEYS.theme}
        disableTransitionOnChange
      >
        <TooltipProvider delayDuration={200}>
          <Toaster />
          <RouterProvider router={router} />
        </TooltipProvider>
      </ThemeProvider>
    </QueryClientProvider>
  )
}
