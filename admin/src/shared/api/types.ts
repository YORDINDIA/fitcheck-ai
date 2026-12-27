/**
 * Wire shapes the generated schema leaves untyped: the auth envelopes and
 * `/admin/me`. Everything else comes from `schemaTypes.ts` / `schema.d.ts`.
 */

export interface Paginated<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export type AdminRole =
  | 'super_admin'
  | 'admin'
  | 'ops'
  | 'support'
  | 'content_editor'

export interface AdminUser {
  id: string
  email: string
  full_name: string | null
  avatar_url: string | null
  is_active: boolean
  role: AdminRole
  created_at: string
  last_login_at: string | null
}

export interface MeResponse {
  user: AdminUser
  role: AdminRole
  /** '*' grants everything */
  permissions: string[]
}

export interface LoginEnvelope {
  data: {
    access_token: string
    refresh_token: string
    user: {
      id: string
      email: string
      full_name: string | null
      avatar_url: string | null
      is_active: boolean
      email_verified: boolean
      created_at: string | null
      last_login_at: string | null
    }
  }
  message: string
}

/**
 * `POST /api/v1/auth/refresh` envelope (backend auth.py returns
 * `{ data: { access_token, refresh_token, user }, message: "OK" }`).
 * The generated schema types the body as `{[key: string]: unknown}`; this
 * hand-written alias pins the shape the client actually consumes. The
 * refreshed user record is not used by the admin surface (identity always
 * comes from `GET /api/v1/admin/me`).
 */
export interface RefreshEnvelope {
  data: {
    access_token: string
    refresh_token: string
    user?: { id: string; email: string }
  }
  message: string
}
