/**
 * Authentication store using Zustand
 * Manages the signed-in user and auth actions. Tokens live in lib/auth only.
 */

import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { toast } from '../components/ui/use-toast';
import type { User, AuthResponse } from '../types';
import * as authApi from '../api/auth';
import { getCurrentUser } from '../api/users';
import { getApiError } from '../lib/errors';
import { logger } from '../lib/logger';
import { refreshTokens, SessionExpiredError } from '../api/client';
import {
  clearTokens,
  resetForcedLogoutFlag,
  restoreTokens,
  setForcedLogoutHandler,
  setTokens,
  type AuthTokens,
} from '../lib/auth';
import { clearRequestCache, request } from '../lib/requestCache';
import { getSupabase } from '../lib/supabase';
import { setActiveSocialImport } from '../lib/active-social-import';
import { resetBatchExtractionStore } from './batchExtractionStore';
import { useJobUiStore } from './jobUiStore';
import { useClosetStore } from './wardrobeStore';
import { useOutfitStore } from './outfitStore';
import { usePhotoshootStore } from './photoshootStore';
import { useSubscriptionStore } from './subscriptionStore';
import { useUpgradePromptStore } from './upgradePromptStore';

// ============================================================================
// AUTH STATE INTERFACE
// ============================================================================

interface AuthState {
  // State
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  error: string | null;
  hasHydrated: boolean;

  // Actions
  login: (email: string, password: string) => Promise<AuthResponse>;
  register: (email: string, password: string, fullName?: string, referralCode?: string) => Promise<AuthResponse>;
  logout: () => Promise<void>;
  refreshToken: () => Promise<void>;
  clearError: () => void;
  setUser: (user: User | null) => void;
  setHasHydrated: (hydrated: boolean) => void;
  /**
   * Re-read the user from the server. Needed because `avatar_url` is a
   * presigned URL that expires after the backend's OBJECT_STORAGE_PRESIGN_TTL
   * (1h): the value captured at rehydration goes dead mid-session, and
   * /users/me re-materializes a fresh one. Coalesced through the request
   * cache; failures keep the existing user.
   */
  refreshUser: () => Promise<void>;
  signInWithGoogle: () => Promise<void>;
  handleOAuthCallback: () => Promise<AuthResponse & { is_new_user: boolean }>;
}

/**
 * Forget everything about the signed-in person. Every way out runs this, since
 * the next account can sign in without a page load and would see what is left.
 */
function clearSession(error: string | null = null) {
  useAuthStore.setState({ user: null, isAuthenticated: false, isLoading: false, error });
  authApi.clearUser();
  setActiveSocialImport(null);
  clearRequestCache();
  useClosetStore.getState().reset();
  useOutfitStore.getState().reset();
  usePhotoshootStore.getState().signOut();
  useSubscriptionStore.getState().reset();
  resetBatchExtractionStore();
  useJobUiStore.getState().clearJob();
  useUpgradePromptStore.getState().close();
}

// ============================================================================
// AUTH STORE
// ============================================================================

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      // Initial state
      user: null,
      isAuthenticated: false,
      isLoading: false,
      error: null,
      hasHydrated: false,

      // Login action
      login: async (email: string, password: string) => {
        set({ isLoading: true, error: null });
        try {
          const response = await authApi.login({ email, password });
          const hasTokens = Boolean(response.access_token && response.refresh_token);
          set({
            user: response.user,
            isAuthenticated: hasTokens,
            isLoading: false,
            error: null,
          });
          if (hasTokens) {
            authApi.storeUser(response.user);
            resetForcedLogoutFlag();
          }
          return response;
        } catch (error) {
          const message = getApiError(error).message || 'Login failed';
          set({
            isLoading: false,
            error: message,
            isAuthenticated: false,
            user: null,
          });
          throw error;
        }
      },

      // Register action
      register: async (email: string, password: string, fullName?: string, referralCode?: string) => {
        set({ isLoading: true, error: null });
        try {
          const response = await authApi.register({
            email,
            password,
            full_name: fullName,
            referral_code: referralCode,
          });
          const hasTokens = Boolean(response.access_token && response.refresh_token);
          set({
            user: response.user,
            isAuthenticated: hasTokens,
            isLoading: false,
            error: null,
          });
          if (hasTokens) {
            authApi.storeUser(response.user);
            resetForcedLogoutFlag();
          }
          return response;
        } catch (error) {
          const message = getApiError(error).message || 'Registration failed';
          set({
            isLoading: false,
            error: message,
            isAuthenticated: false,
            user: null,
          });
          throw error;
        }
      },

      // Logout action
      logout: async () => {
        set({ isLoading: true });
        try {
          await authApi.logout();
        } catch (error) {
          logger.warn('Logout API call failed:', error);
        } finally {
          clearSession();
        }
      },

      // Refresh token action
      refreshToken: async () => {
        try {
          await refreshTokens();
          set({ isAuthenticated: true, error: null });
        } catch (error) {
          if (error instanceof SessionExpiredError) {
            clearTokens();
            clearSession('Token refresh failed');
          }
          throw error;
        }
      },

      // Clear error action
      clearError: () => {
        set({ error: null });
      },

      // Set user action (for manual updates)
      setUser: (user: User | null) => {
        set({ user });
        if (user) {
          authApi.storeUser(user);
        } else {
          authApi.clearUser();
        }
      },

      // Refresh user from the server (fresh avatar URL, profile fields).
      // Rehydration calls this too, so shell-level refreshes coalesce with it:
      // at most one /users/me per freshness window.
      refreshUser: async () => {
        const { user, isAuthenticated } = get();
        if (!isAuthenticated) return;
        try {
          const freshUser = await request(
            `users:me:${user?.id}`,
            () => getCurrentUser(),
            { label: 'authStore.refreshUser' }
          );
          // Drop the response if the session changed mid-flight (logout /
          // re-login) — never overwrite a newer session's user. Compare users,
          // not tokens: this very request may have rotated the token.
          const now = get();
          if (!now.isAuthenticated || now.user?.id !== user?.id) return;
          set({ user: freshUser });
          authApi.storeUser(freshUser);
        } catch (error) {
          // Never clobber a valid user with a failed refresh; a stale
          // presigned avatar URL is cosmetic and the next trigger retries.
          logger.warn('[auth] user refresh failed; keeping cached user', error);
        }
      },

      // Set hydration status (called by persist middleware)
      setHasHydrated: (hydrated: boolean) => {
        set({ hasHydrated: hydrated });
      },

      // Sign in with Google OAuth
      signInWithGoogle: async () => {
        set({ isLoading: true, error: null });
        try {
          const supabase = await getSupabase();
          const { error } = await supabase.auth.signInWithOAuth({
            provider: 'google',
            options: {
              redirectTo: `${window.location.origin}/auth/callback`,
            },
          });
          if (error) throw error;
          // User will be redirected to Google
        } catch (error: unknown) {
          const message = error instanceof Error ? error.message : 'Failed to sign in with Google';
          set({ error: message, isLoading: false });
          throw error;
        }
      },

      // Handle OAuth callback after redirect
      handleOAuthCallback: async () => {
        set({ isLoading: true, error: null });
        try {
          // Get session from Supabase (populated from URL hash after redirect)
          const supabase = await getSupabase();
          const { data: { session }, error } = await supabase.auth.getSession();

          if (error) throw error;
          if (!session) throw new Error('No session found');

          // Get pending referral code from localStorage (saved before OAuth
          // redirect). It stays stashed until the sync actually succeeds so a
          // failed callback (transient getSession/sync error) can be retried
          // without silently dropping the referral.
          const pendingReferralCode = localStorage.getItem('pending_referral_code');

          // Sync profile with backend
          const { user, is_new_user, referral } = await authApi.syncOAuthProfile(
            session.access_token,
            pendingReferralCode || undefined
          );

          // Consumed once the sync succeeded (whether the code was valid or not).
          if (pendingReferralCode) {
            localStorage.removeItem('pending_referral_code');
          }

          const tokens = {
            access_token: session.access_token,
            refresh_token: session.refresh_token,
          };

          // Store tokens in localStorage for API client
          setTokens(tokens);

          set({
            user,
            isAuthenticated: true,
            isLoading: false,
            error: null,
          });

          authApi.storeUser(user);
          resetForcedLogoutFlag();

          // Show toast for referral outcome (success or a transient failure
          // that the backend will retry on next sign-in - RCA 2026-08-04).
          if (referral) {
            if (referral.success) {
              toast({
                title: 'Referral bonus applied!',
                description: referral.message || 'You both get 1 month of Pro free.',
              });
            } else {
              toast({
                title: 'Referral not applied',
                description: referral.message || 'Your referral could not be applied right now.',
                variant: 'destructive',
              });
            }
          }

          return { ...tokens, user, is_new_user };
        } catch (error: unknown) {
          const message = error instanceof Error ? error.message : 'OAuth callback failed';
          set({ error: message, isLoading: false });
          throw error;
        }
      },
    }),
    {
      name: 'fitcheck-auth-storage',
      partialize: (state) => ({
        user: state.user,
        isAuthenticated: state.isAuthenticated,
        // Note: hasHydrated is NOT persisted - it's runtime state
      }),
      merge: (persisted, current) => {
        const saved = persisted as
          | { user?: User | null; isAuthenticated?: boolean; tokens?: AuthTokens | null }
          | undefined;
        const tokens = restoreTokens(saved?.tokens);
        return {
          ...current,
          user: saved?.user ?? null,
          isAuthenticated: Boolean(saved?.isAuthenticated && tokens),
        };
      },
      onRehydrateStorage: () => (state) => {
        state?.setHasHydrated(true);
        // The persisted user can be stale (its avatar_url is presigned, 1h).
        void state?.refreshUser();
      },
    }
  )
);

setForcedLogoutHandler(clearSession);

// ============================================================================
// SELECTORS
// ============================================================================

export const selectUser = (state: AuthState) => state.user;
export const selectIsAuthenticated = (state: AuthState) => state.isAuthenticated;
export const selectIsLoading = (state: AuthState) => state.isLoading;
export const selectAuthError = (state: AuthState) => state.error;
export const selectHasHydrated = (state: AuthState) => state.hasHydrated;

// ============================================================================
// HOOKS
// ============================================================================

/**
 * Hook to get current user
 */
export function useCurrentUser(): User | null {
  return useAuthStore(selectUser);
}

/**
 * Hook to check if user is authenticated
 */
export function useIsAuthenticated(): boolean {
  return useAuthStore(selectIsAuthenticated);
}

/**
 * Hook to check if auth store has hydrated from storage
 */
export function useHasHydrated(): boolean {
  return useAuthStore(selectHasHydrated);
}

/**
 * Hook to get auth loading state
 */
export function useAuthLoading(): boolean {
  return useAuthStore(selectIsLoading);
}

/**
 * Hook to get auth error
 */
export function useAuthError(): string | null {
  return useAuthStore(selectAuthError);
}

/**
 * Hook to get user display name
 */
export function useUserDisplayName(): string {
  const user = useCurrentUser();
  return user?.full_name || user?.email || 'User';
}

/**
 * Hook to get user initials
 */
export function useUserInitials(): string {
  const user = useCurrentUser();
  if (!user?.full_name) return '?';
  const parts = user.full_name.trim().split(' ');
  if (parts.length === 1) {
    return parts[0].charAt(0).toUpperCase();
  }
  return (parts[0].charAt(0) + parts[parts.length - 1].charAt(0)).toUpperCase();
}

/**
 * Hook to get user avatar URL
 */
export function useUserAvatar(): string | undefined {
  const user = useCurrentUser();
  return user?.avatar_url;
}
