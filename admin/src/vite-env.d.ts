/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string
  readonly VITE_SENTRY_DSN?: string
  /** Supabase project URL + publishable (anon) key — Google OAuth sign-in */
  readonly VITE_SUPABASE_URL?: string
  readonly VITE_SUPABASE_PUBLISHABLE_KEY?: string
  readonly VITE_ENABLE_GIFT_VOUCHERS?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
