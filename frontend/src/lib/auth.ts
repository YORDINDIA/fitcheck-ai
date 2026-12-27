/**
 * Auth/token plumbing shared by the API client, stores, and pages.
 *
 * Kept separate from api/client.ts so the HTTP transport layer owns retries
 * and interceptors only, while auth flow decisions (token CRUD, forced
 * logout redirects) live in a single, testable module.
 *
 * `fitcheck_auth_tokens` is the only copy of the token pair. Read it with
 * getTokens(); never cache the pair in a store, or a later write brings back
 * tokens the server has already rotated out.
 */

import { authCookieName, setAuthSessionCookie, clearAuthSessionCookie } from './sessionCookie';

const TOKEN_STORAGE_KEY = 'fitcheck_auth_tokens';
const AUTH_STORAGE_KEY = 'fitcheck-auth-storage';
const USER_STORAGE_KEY = 'fitcheck_user';
/** Older builds put the access token itself in the name of these keys. */
const TOKEN_NAMED_KEY_PREFIX = 'fitcheck_calendar_connected_';

export interface AuthTokens {
  access_token: string;
  refresh_token: string;
}

let hasForcedLogout = false;
let onForcedLogout: (() => void) | null = null;

/** authStore empties the stores here; importing them from this module would be a cycle. */
export function setForcedLogoutHandler(handler: () => void): void {
  onForcedLogout = handler;
}

export function forceLogout(): void {
  if (hasForcedLogout) return;
  hasForcedLogout = true;
  clearTokens();
  onForcedLogout?.();
  if (typeof window !== 'undefined') {
    // Preserve the current path as returnTo so a re-login returns the user to
    // where they were instead of dumping them on the dashboard. Guard against
    // /auth/* paths (e.g. a 401 on the OAuth callback) to avoid a redirect loop.
    const currentPath = window.location.pathname + window.location.search;
    const isAuthPage = currentPath.startsWith('/auth/');
    if (!isAuthPage && currentPath && currentPath !== '/') {
      window.location.href = `/auth/login?returnTo=${encodeURIComponent(currentPath)}`;
    } else {
      window.location.href = '/auth/login';
    }
  }
}

export function resetForcedLogoutFlag(): void {
  hasForcedLogout = false;
}

export function getTokens(): AuthTokens | null {
  try {
    const stored = localStorage.getItem(TOKEN_STORAGE_KEY);
    return stored ? JSON.parse(stored) : null;
  } catch {
    return null;
  }
}

export function setTokens(tokens: AuthTokens): void {
  localStorage.setItem(TOKEN_STORAGE_KEY, JSON.stringify(tokens));
  // Worker-mode image serving reads the access token from the
  // `sb-<ref>-auth-token` cookie (TD-068); keep it in sync on every write so
  // an app left open across a token rotation never presents an expired one.
  setAuthSessionCookie(tokens.access_token);
}

/**
 * Page load: return the stored pair, or adopt the copy older builds kept inside
 * the persisted auth store when it is the only one left.
 */
export function restoreTokens(legacyTokens?: AuthTokens | null): AuthTokens | null {
  Object.keys(localStorage)
    .filter((key) => key.startsWith(TOKEN_NAMED_KEY_PREFIX))
    .forEach((key) => localStorage.removeItem(key));

  const stored = getTokens();
  if (stored) {
    setAuthSessionCookie(stored.access_token);
    return stored;
  }
  if (!legacyTokens?.access_token || !legacyTokens.refresh_token) return null;
  setTokens(legacyTokens);
  return legacyTokens;
}

export function clearTokens(): void {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  localStorage.removeItem(AUTH_STORAGE_KEY);
  localStorage.removeItem(USER_STORAGE_KEY);
  // supabase-js keeps its own copy of a Google sign-in under the cookie's name.
  const supabaseKey = authCookieName();
  if (supabaseKey) localStorage.removeItem(supabaseKey);
  clearAuthSessionCookie();
}

export function getAccessToken(): string | null {
  return getTokens()?.access_token || null;
}

export { hasForcedLogout };

function tokenPayload(jwt: string): { exp?: unknown; sub?: unknown } {
  const b64 = jwt.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
  return JSON.parse(atob(b64.padEnd(b64.length + ((4 - (b64.length % 4)) % 4), '=')));
}

export function isTokenExpired(jwt: string): boolean {
  try {
    const { exp } = tokenPayload(jwt);
    return typeof exp === 'number' && exp * 1000 < Date.now() + 30_000;
  } catch {
    return false;
  }
}

/** Whose answers the next request gets: the scope of a request cache key. */
export function getTokenUserId(): string {
  try {
    return String(tokenPayload(getAccessToken() ?? '').sub ?? 'anon');
  } catch {
    return 'anon';
  }
}
