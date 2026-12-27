/**
 * The backend is authoritative: `/api/v1/admin/me` sends the permission list and
 * every endpoint re-checks it. `can()` only decides what the UI shows.
 */

export type AdminRole =
  | 'super_admin'
  | 'admin'
  | 'ops'
  | 'support'
  | 'content_editor'

export const ADMIN_ROLES: readonly AdminRole[] = [
  'super_admin',
  'admin',
  'ops',
  'support',
  'content_editor',
]

/**
 * Whether a permission list (from `/admin/me`) grants `required`.
 * `'*'` in the list grants everything. `required` may be a single permission
 * or a list where ANY match is sufficient.
 */
export function can(
  permissions: readonly string[] | undefined | null,
  required: string | readonly string[],
): boolean {
  if (!permissions) return false
  if (permissions.includes('*')) return true
  const wanted: readonly string[] = Array.isArray(required) ? required : [required]
  return wanted.some((perm) => permissions.includes(perm))
}
