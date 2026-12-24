/**
 * Outfits store using Zustand
 * Manages outfits, creation state, and UI state for outfits
 */

import { create } from 'zustand';
import { useShallow } from 'zustand/react/shallow';
import type { Outfit, OutfitImage, Style, Season, OutfitFilters as ApiOutfitFilters } from '../types';
import * as outfitsApi from '../api/outfits';
import { generateOutfit, type OutfitItemInput } from '../api/ai';
import { skipToast, toastFailedRequest } from '../api/client';
import { getApiError, RATE_LIMIT_EXCEEDED, type ApiError } from '../lib/errors';
import { withRetry } from '../lib/retry';
import { logger } from '../lib/logger';
import { useJobUiStore } from '../stores/jobUiStore';
import { useUpgradePromptStore } from '../stores/upgradePromptStore';
import {
  request as cacheRequest,
  invalidateRequest,
  invalidateRequestsByPrefix,
  trackSaves,
} from '../lib/requestCache';
import { getAccessToken } from '../lib/auth';

// ============================================================================
// REQUEST CACHE KEYS
// ============================================================================

const outfitSaves = trackSaves();

/**
 * Stable cache key for an outfit list request, scoped to the current user and
 * covering every server-filter dimension that changes the result set.
 */
function outfitListKey(filters: OutfitState['filters'], page: number, pageSize: number): string {
  const userId = getAccessToken() || 'anon'
  return [
    `outfits:list:${userId}`,
    `page=${page}`,
    `page_size=${pageSize}`,
    `style=${filters.style}`,
    `season=${filters.season}`,
    `search=${filters.search}`,
    `fav=${filters.isFavorite}`,
  ].join('|')
}

export function outfitDetailKey(id: string): string {
  return `outfits:detail:${getAccessToken() || 'anon'}:${id}`
}

/**
 * Drop every cached outfit list key for the current user (mutations change
 * list-affecting fields / totals). Exported so auto-outfit creation outside
 * the store (lib/outfit-from-upload) invalidates the same keys (F1-05).
 */
export function invalidateOutfitList(): void {
  outfitSaves.saved();
  invalidateRequestsByPrefix(`outfits:list:${getAccessToken() || 'anon'}|`)
}

// ============================================================================
// OUTFIT STATE INTERFACE
// ============================================================================

interface OutfitState {
  // Outfits data
  outfits: Outfit[];
  selectedOutfit: Outfit | null;
  selectedOutfits: Set<string>;

  /**
   * Draft state for the Create Outfit page (`/outfits/new`).
   * There is deliberately no `isCreating` flag any more: creation is a ROUTE, so
   * the URL is what says whether you are creating. A boolean in the store that
   * mirrors the router is a second source of truth waiting to disagree.
   */
  creationItems: Set<string>;
  creationName: string;
  creationDescription: string;
  creationStyle?: Style;
  creationSeason?: Season;
  creationTags: string[];
  creationOccasion: string;

  /**
   * Preview-before-save state.
   *
   * This is the whole redesign in five fields: a generation is produced, held in
   * memory, LOOKED AT, and only then attached to an outfit that is created at
   * that moment. Nothing is persisted until the user approves, and approving
   * costs no further generation because these bytes are what gets uploaded.
   */
  previewStatus: 'idle' | 'processing' | 'ready' | 'failed';
  previewImageDataUrl: string | null;
  previewMeta: { provider: string; model: string; prompt: string } | null;
  previewError: string | null;
  /**
   * Fingerprint of the draft the preview was generated FROM (sorted item ids +
   * style). Compared against the live draft to detect a preview that no longer
   * depicts the current selection, so the UI can say so instead of quietly
   * showing a picture of different clothes.
   */
  previewSourceKey: string | null;

  // Generation state. `generatingOutfits` is the only record: the pane status
  // and the "any job in flight" flag are read from that map.
  generationId: string | null;
  generatedImageUrl: string | null;

  // Per-outfit jobs: pane generate and auto-generate after create
  generatingOutfits: OutfitGenerationMap;

  // Filters
  filters: {
    style: Style | 'all';
    season: Season | 'all';
    search: string;
    isFavorite: boolean;
  };

  // UI state
  isLoading: boolean;
  /**
   * Append-page fetch for infinite scroll. Deliberately separate from
   * `isLoading`: appending a page must NOT swap the whole grid for a skeleton.
   * (Mirrors the wardrobe store's `isLoadingMore`.)
   */
  isLoadingMore: boolean;
  /**
   * Detail-pane fetch, deliberately separate from `isLoading`.
   * `isLoading` swaps the whole grid for a skeleton; a deep link to
   * /outfits/:id must not blank the list it is being shown beside.
   */
  isDetailLoading: boolean;
  isGridView: boolean;
  viewMode: 'all' | 'favorites' | 'recent';
  sortBy: 'name' | 'date_added' | 'times_worn';
  sortOrder: 'asc' | 'desc';

  // Error state
  error: ApiError | null;

  // Pagination
  page: number;
  pageSize: number;
  totalOutfits: number;
  hasMore: boolean;

  /**
   * Session/request generation guard (F1-11): bumped on every `reset()`. Async
   * reads capture the generation BEFORE their await and drop the response when
   * it no longer matches — so a request begun before logout cannot repopulate
   * the reset store with the previous account's outfits after another account
   * signs in.
   */
  resetEpoch: number;
  /**
   * Monotonic token bumped at the start of every page-1 `fetchOutfits` and
   * captured by `fetchMore` before its await. Guards against out-of-order list
   * responses (a slow earlier query resolving AFTER a newer one) so stale
   * results never overwrite/append onto the current grid. Mirrors the
   * wardrobeStore.listFetchEpoch mechanism.
   */
  listFetchEpoch: number;
  // Actions
  fetchOutfits: (refresh?: boolean) => Promise<void>;
  /** Append the next page (infinite scroll). No-op while a fetch is in flight or the list is exhausted. */
  fetchMore: () => Promise<void>;
  fetchOutfitById: (id: string) => Promise<void>;
  setSelectedOutfit: (outfit: Outfit | null) => void;
  toggleOutfitSelected: (outfitId: string) => void;
  clearSelectedOutfits: () => void;
  setFilter: <K extends keyof OutfitState['filters']>(filter: K, value: OutfitState['filters'][K]) => void;
  resetFilters: () => void;
  setViewMode: (mode: 'all' | 'favorites' | 'recent') => void;
  setSortBy: (sortBy: OutfitState['sortBy']) => void;
  setSortOrder: (order: 'asc' | 'desc') => void;
  setGridView: (isGrid: boolean) => void;
  toggleOutfitFavorite: (outfitId: string) => Promise<void>;
  markOutfitAsWorn: (outfitId: string) => Promise<void>;
  duplicateOutfit: (outfitId: string) => Promise<Outfit>;
  deleteOutfit: (outfitId: string) => Promise<void>;
  deleteSelectedOutfits: () => Promise<void>;
  setPage: (page: number) => void;
  /** Reset all in-memory outfit state (logout / user switch). */
  reset: () => void;

  // Draft actions
  resetOutfitDraft: () => void;
  setCreationItems: (itemIds: string[]) => void;
  toggleCreationItem: (itemId: string) => void;
  setCreationName: (name: string) => void;
  setCreationDescription: (description: string) => void;
  setCreationStyle: (style?: Style) => void;
  setCreationSeason: (season?: Season) => void;
  setCreationTags: (tags: string[]) => void;
  setCreationOccasion: (occasion: string) => void;

  // Preview-before-save actions
  /** The ONLY metered spend in the create flow. Creates no outfit row. */
  generateOutfitPreview: (promptItems: OutfitItemInput[]) => Promise<void>;
  discardOutfitPreview: () => void;
  /** Creates the outfit, then attaches the already-generated bytes. Free. */
  saveOutfitFromDraft: () => Promise<Outfit>;

  // Generation actions
  startGeneration: (outfitId: string, request?: { pose?: string; variations?: number; lighting?: string; body_profile_id?: string }) => Promise<void>;
  /**
   * Fire-and-forget generation for a newly created outfit (marks it in
   * `generatingOutfits`). `useSourcePhoto` is the upload flow's opt-in: pass
   * true only when this outfit was built from one uploaded photo's extracted
   * items, so the backend can send the original photo as an "as worn"
   * reference. Default false keeps the builder/retry paths unchanged.
   */
  startGenerationForNewOutfit: (outfitId: string, options?: { useSourcePhoto?: boolean }) => void;
  resetGeneration: () => void;
  clearError: () => void;
}

// ============================================================================
// INITIAL FILTERS STATE
// ============================================================================

const initialFilters: OutfitState['filters'] = {
  style: 'all',
  season: 'all',
  search: '',
  isFavorite: false,
};

/**
 * A fresh draft.
 *
 * `creationStyle` / `creationSeason` are SEEDED rather than left undefined: the
 * meta bar's Select shows "casual" / "all-season" as its resting value, and a
 * control that displays a value the payload does not carry is a lie. The old
 * dialog papered over this with a mount effect that wrote the defaults in as a
 * side-effect; the draft owns its own defaults now.
 *
 * Literals rather than an import from `components/outfits/create/constants`:
 * a store must not depend on a component module (ARCHITECTURE.md).
 */
const initialCreationState = {
  creationItems: new Set<string>(),
  creationName: '',
  creationDescription: '',
  creationStyle: 'casual' as Style | undefined,
  creationSeason: 'all-season' as Season | undefined,
  creationTags: [] as string[],
  creationOccasion: '',
};

/** No preview held, nothing spent. */
const initialPreviewState = {
  previewStatus: 'idle' as OutfitState['previewStatus'],
  previewImageDataUrl: null as string | null,
  previewMeta: null as OutfitState['previewMeta'],
  previewError: null as string | null,
  previewSourceKey: null as string | null,
};

/**
 * Fingerprint of the draft a preview depicts.
 *
 * Item ids are SORTED, so re-picking the same pieces in a different order does
 * not falsely invalidate a good render, while adding, removing or restyling
 * anything does. Style is in the key because it is part of the prompt.
 */
function draftPreviewKey(itemIds: Iterable<string>, style?: Style): string {
  return `${[...itemIds].sort().join(',')}|${style || 'casual'}`;
}

// ============================================================================
// HELPER FUNCTION
// ============================================================================

function applyFiltersAndSort(
  outfits: Outfit[],
  filters: OutfitState['filters'],
  sortBy: OutfitState['sortBy'],
  sortOrder: OutfitState['sortOrder']
): Outfit[] {
  let filtered = [...outfits];

  // Apply style filter
  if (filters.style !== 'all') {
    filtered = filtered.filter((outfit) => outfit.style === filters.style);
  }

  // Apply season filter
  if (filters.season !== 'all') {
    filtered = filtered.filter((outfit) => outfit.season === filters.season);
  }

  // Apply favorite filter
  if (filters.isFavorite) {
    filtered = filtered.filter((outfit) => outfit.is_favorite);
  }

  // Apply search filter
  if (filters.search) {
    const searchLower = filters.search.toLowerCase();
    filtered = filtered.filter(
      (outfit) =>
        outfit.name.toLowerCase().includes(searchLower) ||
        outfit.description?.toLowerCase().includes(searchLower) ||
        outfit.tags.some((tag) => tag.toLowerCase().includes(searchLower)) ||
        outfit.occasion?.toLowerCase().includes(searchLower)
    );
  }

  // Apply sorting
  filtered.sort((a, b) => {
    let comparison = 0;

    switch (sortBy) {
      case 'name':
        comparison = a.name.localeCompare(b.name);
        break;
      case 'date_added':
        comparison = new Date(a.created_at).getTime() - new Date(b.created_at).getTime();
        break;
      case 'times_worn':
        comparison = a.worn_count - b.worn_count;
        break;
    }

    return sortOrder === 'asc' ? comparison : -comparison;
  });

  return filtered;
}

/** List fields after the server created `outfit`. */
export function withNewOutfit(state: OutfitState, outfit: Outfit) {
  return { outfits: [outfit, ...state.outfits], totalOutfits: state.totalOutfits + 1 };
}

/** State after the server deleted `ids`. An open detail pane must not keep showing one of them. */
function withoutOutfits(state: OutfitState, ids: Set<string>): Partial<OutfitState> {
  return {
    outfits: state.outfits.filter((o) => !ids.has(o.id)),
    selectedOutfit:
      state.selectedOutfit && ids.has(state.selectedOutfit.id) ? null : state.selectedOutfit,
    selectedOutfits: new Set([...state.selectedOutfits].filter((id) => !ids.has(id))),
    totalOutfits: Math.max(0, state.totalOutfits - ids.size),
  };
}

/** State after `image` was attached to an outfit. A new primary look demotes the old one. */
function withNewLook(state: OutfitState, outfitId: string, image: OutfitImage): Partial<OutfitState> {
  const attach = (outfit: Outfit): Outfit => ({
    ...outfit,
    images: [
      ...(outfit.images || []).map((img) => ({
        ...img,
        is_primary: image.is_primary ? false : img.is_primary,
      })),
      image,
    ],
  });
  return {
    outfits: state.outfits.map((o) => (o.id === outfitId ? attach(o) : o)),
    selectedOutfit:
      state.selectedOutfit?.id === outfitId ? attach(state.selectedOutfit) : state.selectedOutfit,
  };
}

/**
 * The only place that asks the backend to render an outfit. Retries transient
 * failures quietly, then opens the upgrade prompt for the user's own plan limit
 * and throws. `toastOnFailure` is off for screens that show the error inline.
 */
async function renderOutfitImage(
  promptItems: OutfitItemInput[],
  options: {
    style?: string;
    pose: string;
    lighting: string;
    useSourcePhoto?: boolean;
    toastOnFailure: boolean;
  }
): Promise<{ imageUrl: string; meta: { provider: string; model: string; prompt: string } }> {
  const result = await withRetry(
    () =>
      generateOutfit(
        promptItems,
        {
          style: options.style || 'casual',
          pose: options.pose,
          lighting: options.lighting,
          include_model: true,
          include_user_face: true,
          use_body_profile: true,
          useSourcePhoto: options.useSourcePhoto ?? false,
        },
        // Without this every attempt would toast.
        skipToast
      ),
    {
      maxRetries: 3,
      initialDelayMs: 2000, // AI operations need longer initial delay
      backoffFactor: 2,
      onRetry: (attempt, error, delayMs) => {
        logger.info(`Retrying outfit render, attempt ${attempt}, waiting ${delayMs}ms`, error);
      },
    }
  );

  if (!result.success || !result.data) {
    const apiError = getApiError(result.error);
    if (apiError.code === RATE_LIMIT_EXCEEDED) {
      useUpgradePromptStore.getState().open('rate_limit', apiError.message);
    } else if (options.toastOnFailure) {
      toastFailedRequest(result.error);
    }
    throw result.error || new Error('AI image generation failed after retries');
  }

  const { image_url, image_base64, provider, model, prompt } = result.data;
  if (!image_url && !image_base64) {
    throw new Error('The render came back empty');
  }
  return {
    imageUrl: image_url || `data:image/png;base64,${image_base64}`,
    meta: { provider, model, prompt },
  };
}

/**
 * Call before slow work; the answer tells whether that person has signed out
 * since. What arrives then must not land in the next account's store.
 */
export function watchSignOut(): () => boolean {
  const epoch = useOutfitStore.getState().resetEpoch;
  return () => useOutfitStore.getState().resetEpoch !== epoch;
}

/** Render a saved outfit, upload the result as its primary look and show it. */
async function generateAndAttachLook(
  outfitId: string,
  options: {
    pose: string;
    lighting: string;
    useSourcePhoto?: boolean;
    upload: Omit<Parameters<typeof outfitsApi.uploadOutfitImage>[2], 'isPrimary'>;
  }
): Promise<OutfitImage> {
  const isSignedOut = watchSignOut();
  const { outfits, selectedOutfit } = useOutfitStore.getState();
  const outfit =
    outfits.find((o) => o.id === outfitId) ||
    (selectedOutfit?.id === outfitId ? selectedOutfit : await outfitsApi.getOutfit(outfitId));

  const itemIds = new Set(outfit.item_ids);
  const promptItems = (await outfitsApi.getAvailableItems(outfit.item_ids))
    .filter((it) => itemIds.has(it.id))
    // item_id lets the backend fetch this item's own image and send it to the
    // model as a garment reference. it.image_url stays unused on purpose.
    .map((it) => ({ item_id: it.id, name: it.name, category: it.category, colors: it.colors }));
  if (promptItems.length === 0) {
    throw new Error('No outfit items available for generation');
  }

  const { imageUrl } = await renderOutfitImage(promptItems, {
    style: outfit.style,
    pose: options.pose,
    lighting: options.lighting,
    useSourcePhoto: options.useSourcePhoto,
    toastOnFailure: true,
  });
  if (isSignedOut()) throw new Error('Signed out');
  const imageFile = await dataUrlToFile(imageUrl, `outfit-${outfitId}-${Date.now()}.png`);
  const image = await outfitsApi.uploadOutfitImage(outfitId, imageFile, {
    ...options.upload,
    isPrimary: true,
  });
  if (isSignedOut()) return image;

  invalidateOutfitList();
  invalidateRequest(outfitDetailKey(outfitId));
  useOutfitStore.setState((state) => {
    // Also clears a `failed` entry left by an earlier attempt.
    const generatingOutfits = new Map(state.generatingOutfits);
    generatingOutfits.delete(outfitId);
    return { ...withNewLook(state, outfitId, image), generatingOutfits };
  });
  useJobUiStore.getState().clearJob('outfit-generate');
  return image;
}

/**
 * Generation failures go only into `generatingOutfits` (card and pane show a
 * retry there). The store's `error` would replace the whole outfit list.
 */
function markLookFailed(outfitId: string, message: string): void {
  useOutfitStore.setState((state) => ({
    generatingOutfits: withGenerationEntry(state.generatingOutfits, outfitId, {
      status: 'failed',
      error: message,
    }),
  }));
  useJobUiStore.getState().clearJob('outfit-generate');
}

async function dataUrlToFile(dataUrl: string, filename: string): Promise<File> {
  const resp = await fetch(dataUrl);
  const blob = await resp.blob();
  return new File([blob], filename, { type: blob.type || 'image/png' });
}

function mapPoseToPrompt(pose?: string): string {
  const p = (pose || '').toLowerCase();
  if (p.includes('side')) return 'standing side';
  if (p.includes('back')) return 'standing back';
  return 'standing front';
}

// ============================================================================
// OUTFIT STORE
// ============================================================================

/** Generation job per outfit. `pending` and `processing` are in flight. */
export type OutfitGenerationMap = Map<string, {
  status: 'pending' | 'processing' | 'completed' | 'failed';
  error?: string;
}>;

/** What the outfit pane shows. `idle` means the map holds no job for the outfit. */
export type GenerationStatus = 'idle' | 'pending' | 'processing' | 'failed';

/** Status of one outfit's job, read only from the `generatingOutfits` map. */
export function generationStatusOf(
  map: OutfitGenerationMap,
  outfitId: string | null | undefined,
): GenerationStatus {
  const status = outfitId ? map.get(outfitId)?.status : undefined;
  return status === 'pending' || status === 'processing' || status === 'failed' ? status : 'idle';
}

/** True while any outfit has a job in flight: a pane generate or an auto-generate after create. */
export function hasGenerationInFlight(map: OutfitGenerationMap): boolean {
  for (const entry of map.values()) {
    if (entry.status === 'pending' || entry.status === 'processing') return true;
  }
  return false;
}

function withGenerationEntry(
  map: OutfitGenerationMap,
  outfitId: string,
  entry: { status: 'pending' | 'processing' | 'failed'; error?: string },
): OutfitGenerationMap {
  const next = new Map(map);
  next.set(outfitId, entry);
  return next;
}

export const useOutfitStore = create<OutfitState>((set, get) => ({
  // Initial state
  outfits: [],
  selectedOutfit: null,
  selectedOutfits: new Set(),
  generationId: null,
  generatedImageUrl: null,
  generatingOutfits: new Map(),
  ...initialCreationState,
  ...initialPreviewState,
  filters: initialFilters,
  isLoading: false,
  isLoadingMore: false,
  isDetailLoading: false,
  isGridView: true,
  viewMode: 'all',
  sortBy: 'date_added',
  sortOrder: 'desc',
  error: null,
  page: 1,
  pageSize: 24,
  totalOutfits: 0,
  hasMore: true,
  resetEpoch: 0,
  listFetchEpoch: 0,

  // Reset every piece of in-memory outfit state (F1-04): logout / forced
  // logout / user switch must never leave the previous account's outfits,
  // draft, preview, or generation state visible to the next sign-in. The wire
  // cache is dropped separately (clearRequestCache).
  reset: () => {
    set({
      outfits: [],
      selectedOutfit: null,
      selectedOutfits: new Set(),
      generationId: null,
      generatedImageUrl: null,
      generatingOutfits: new Map(),
      ...initialCreationState,
      ...initialPreviewState,
      filters: initialFilters,
      isLoading: false,
      isLoadingMore: false,
      isDetailLoading: false,
      isGridView: true,
      viewMode: 'all',
      sortBy: 'date_added',
      sortOrder: 'desc',
      error: null,
      page: 1,
      pageSize: 24,
      totalOutfits: 0,
      hasMore: true,
      // Invalidate every in-flight read started before this reset (F1-11).
      resetEpoch: get().resetEpoch + 1,
    });
  },

  // Fetch outfits
  fetchOutfits: async (refresh = false) => {
    const state = get();
    const { filters, pageSize } = state;

    // Entry points always fetch page 1 — the store's `page` only advances via
    // `fetchMore`, so a later plain `fetchOutfits()` must replace, not append.
    // `refresh` stays the cache-busting flag (see `cacheRequest` below).
    const newPage = 1;
    const apiFilters: ApiOutfitFilters = {
      page: newPage,
      page_size: pageSize,
    };

    if (filters.style !== 'all') apiFilters.style = filters.style;
    if (filters.season !== 'all') apiFilters.season = filters.season;
    if (filters.search) apiFilters.search = filters.search;
    if (filters.isFavorite) apiFilters.is_favorite = true;

    const cacheKey = outfitListKey(filters, newPage, pageSize);

    set({ isLoading: true, error: null });
    // F1-11: capture the session generation BEFORE the await; a logout/reset
    // that lands while this request is in flight bumps it, and the response
    // must not repopulate the reset store with the prior account's outfits.
    const generation = get().resetEpoch;
    // Bump the list-fetch token so a slow earlier query (e.g. a debounced
    // search whose response arrives AFTER a newer query's) cannot overwrite
    // the grid with stale results.
    const listGeneration = get().listFetchEpoch + 1;
    set({ listFetchEpoch: listGeneration });

    try {
      // Coalesce concurrent identical fetches (StrictMode double-mount, two
      // components asking for the same list) onto one wire request, and reuse
      // a fresh result instead of re-requesting on every mount.
      const response = await outfitSaves.read(() =>
        cacheRequest(
          cacheKey,
          () => outfitsApi.getOutfits(apiFilters),
          { force: refresh, label: 'outfitStore.fetchOutfits' }
        )
      );
      if (get().resetEpoch !== generation) return;
      if (get().listFetchEpoch !== listGeneration) return;

      set({
        // Unconditional replacement: a non-paging caller must never append
        // page N onto a list that already contains it (duplicate tiles).
        outfits: response.outfits,
        totalOutfits: response.total,
        hasMore: response.has_next,
        page: newPage,
        isLoading: false,
        // Keep generatingOutfits across refresh so mid-flight auto-gen badges
        // and job pills are not wiped while AI is still running.
      });
    } catch (error) {
      // F1-11: a pre-logout rejection must not write into the reset store.
      if (get().resetEpoch !== generation) return;
      if (get().listFetchEpoch !== listGeneration) return;
      const apiError = getApiError(error);
      set({ error: apiError, isLoading: false });
    }
  },

  // Append the next page of the current query. Used by infinite scroll; keeps
  // the loaded grid intact (no skeleton) while more outfits stream in. Mirrors
  // the wardrobe store: no cache (an append is always fresh), and a hard guard
  // against concurrent/duplicate fetches.
  fetchMore: async () => {
    const state = get();
    if (state.isLoading || state.isLoadingMore || !state.hasMore) return;

    set({ isLoadingMore: true, error: null });
    // F1-11: capture the session generation before the await (see fetchOutfits).
    const generation = get().resetEpoch;
    // Capture the list-fetch generation: a page-2 request started before a
    // filter/refresh must not append its old-query rows after the new page-1
    // result. fetchMore does NOT bump the token — only page-1 queries start a
    // new query epoch (mirrors wardrobeStore).
    const listGeneration = get().listFetchEpoch;
    try {
      const nextPage = state.page + 1;
      const apiFilters: ApiOutfitFilters = {
        page: nextPage,
        page_size: state.pageSize,
      };
      const { filters } = state;
      if (filters.style !== 'all') apiFilters.style = filters.style;
      if (filters.season !== 'all') apiFilters.season = filters.season;
      // F1-02: search is sent on EVERY page, mirroring fetchOutfits page 1 —
      // a page-2 fetch without it continued an unfiltered set and stranded
      // matching outfits past the offset.
      if (filters.search) apiFilters.search = filters.search;
      if (filters.isFavorite) apiFilters.is_favorite = true;

      const response = await outfitSaves.read(() => outfitsApi.getOutfits(apiFilters));
      // F1-01: re-read AFTER the await — a concurrent refresh that resolved
      // meanwhile must not be clobbered by the pre-await snapshot. F1-09:
      // dedupe by id so offset pagination cannot double tiles after a
      // concurrent mutation reordered the list. F1-11: drop the response if a
      // logout/reset happened while it was in flight.
      if (get().resetEpoch !== generation) return;
      // Drop a stale page-2 response from a superseded query; clear the
      // load-more spinner explicitly since the newer page-1 fetch never
      // touches it.
      if (get().listFetchEpoch !== listGeneration) {
        set({ isLoadingMore: false });
        return;
      }
      const currentState = get();
      const seen = new Set(currentState.outfits.map((o) => o.id));
      const fresh = response.outfits.filter((outfit) => {
        if (seen.has(outfit.id)) return false;
        seen.add(outfit.id);
        return true;
      });
      const newOutfits = [...currentState.outfits, ...fresh];
      set({
        outfits: newOutfits,
        totalOutfits: response.total,
        hasMore: response.has_next,
        page: nextPage,
        isLoadingMore: false,
      });
    } catch (error) {
      if (get().resetEpoch !== generation) return;
      if (get().listFetchEpoch !== listGeneration) {
        set({ isLoadingMore: false });
        return;
      }
      const apiError = getApiError(error);
      set({ error: apiError, isLoadingMore: false });
    }
  },

  // Fetch single outfit by ID
  fetchOutfitById: async (id: string) => {
    // isDetailLoading, not isLoading: see the field comment.
    set({ isDetailLoading: true, error: null });
    // F1-11: capture the session generation before the await (see fetchOutfits).
    const generation = get().resetEpoch;
    try {
      const outfit = await outfitSaves.read(() =>
        cacheRequest(
          outfitDetailKey(id),
          () => outfitsApi.getOutfit(id),
          { label: 'outfitStore.fetchOutfitById' }
        )
      );
      if (get().resetEpoch !== generation) return;
      const state = get();
      const index = state.outfits.findIndex((o) => o.id === id);
      const newOutfits = [...state.outfits];
      if (index !== -1) {
        newOutfits[index] = outfit;
      } else {
        newOutfits.push(outfit);
      }

      set({
        outfits: newOutfits,
        selectedOutfit: outfit,
        isDetailLoading: false,
      });
    } catch (error) {
      if (get().resetEpoch !== generation) return;
      const apiError = getApiError(error);
      set({ error: apiError, isDetailLoading: false });
    }
  },

  // Set selected outfit
  setSelectedOutfit: (outfit: Outfit | null) => {
    set({ selectedOutfit: outfit });
  },

  // Toggle outfit selection
  toggleOutfitSelected: (outfitId: string) => {
    const state = get();
    const newSelected = new Set(state.selectedOutfits);
    if (newSelected.has(outfitId)) {
      newSelected.delete(outfitId);
    } else {
      newSelected.add(outfitId);
    }
    set({ selectedOutfits: newSelected });
  },

  // Clear selected outfits
  clearSelectedOutfits: () => {
    set({ selectedOutfits: new Set() });
  },

  // Set filter
  setFilter: <K extends keyof OutfitState['filters']>(filter: K, value: OutfitState['filters'][K]) => {
    set({ filters: { ...get().filters, [filter]: value }, page: 1 });
  },

  // Reset filters
  resetFilters: () => {
    set({ filters: initialFilters, page: 1 });
  },

  // Set view mode
  setViewMode: (mode: 'all' | 'favorites' | 'recent') => {
    set({ viewMode: mode, page: 1, filters: { ...get().filters, isFavorite: mode === 'favorites' } });
  },

  // Set sort by
  setSortBy: (sortBy: OutfitState['sortBy']) => {
    set({ sortBy });
  },

  // Set sort order
  setSortOrder: (sortOrder: 'asc' | 'desc') => {
    set({ sortOrder });
  },

  // Set grid view
  setGridView: (isGrid: boolean) => {
    set({ isGridView: isGrid });
  },

  // Toggle outfit favorite
  toggleOutfitFavorite: async (outfitId: string) => {
    try {
      const updated = await outfitsApi.toggleOutfitFavorite(outfitId);
      invalidateOutfitList();
      invalidateRequest(outfitDetailKey(outfitId));
      // F1-06: re-read AFTER the await — the pre-await snapshot would clobber
      // pages appended by a concurrent fetchOutfits/fetchMore (the wardrobe
      // store's mutations were reworked the same way).
      const state = get();
      const newOutfits = state.outfits.map((outfit) =>
        outfit.id === outfitId ? { ...outfit, is_favorite: updated.is_favorite } : outfit
      );
      set({
        outfits: newOutfits,
        selectedOutfit:
          state.selectedOutfit?.id === outfitId
            ? { ...state.selectedOutfit, is_favorite: updated.is_favorite }
            : state.selectedOutfit,
      });
    } catch (error) {
      const apiError = getApiError(error);
      set({ error: apiError });
    }
  },

  // Mark outfit as worn
  markOutfitAsWorn: async (outfitId: string) => {
    try {
      const updated = await outfitsApi.markOutfitAsWorn(outfitId);
      invalidateOutfitList();
      invalidateRequest(outfitDetailKey(outfitId));
      const state = get();
      const newOutfits = state.outfits.map((o) =>
        o.id === outfitId
          ? { ...o, worn_count: updated.worn_count, last_worn_at: updated.last_worn_at }
          : o
      );

      set({
        outfits: newOutfits,
        selectedOutfit:
          state.selectedOutfit?.id === outfitId
            ? { ...state.selectedOutfit, worn_count: updated.worn_count, last_worn_at: updated.last_worn_at }
            : state.selectedOutfit,
      });
    } catch (error) {
      const apiError = getApiError(error);
      set({ error: apiError });
      throw error;
    }
  },

  // Duplicate outfit
  duplicateOutfit: async (outfitId: string) => {
    const isSignedOut = watchSignOut();
    try {
      const duplicated = await outfitsApi.duplicateOutfit(outfitId);
      if (isSignedOut()) return duplicated;
      invalidateOutfitList();
      set((state) => withNewOutfit(state, duplicated));
      return duplicated;
    } catch (error) {
      const apiError = getApiError(error);
      set({ error: apiError });
      throw error;
    }
  },

  // Delete outfit
  deleteOutfit: async (outfitId: string) => {
    try {
      await outfitsApi.deleteOutfit(outfitId);
      invalidateOutfitList();
      invalidateRequest(outfitDetailKey(outfitId));
      set((state) => withoutOutfits(state, new Set([outfitId])));
    } catch (error) {
      const apiError = getApiError(error);
      set({ error: apiError });
      throw error;
    }
  },

  // Delete selected outfits
  deleteSelectedOutfits: async () => {
    const { selectedOutfits } = get();
    if (selectedOutfits.size === 0) return;

    try {
      await outfitsApi.batchDeleteOutfits(Array.from(selectedOutfits));
      invalidateOutfitList();
      Array.from(selectedOutfits).forEach((id) => invalidateRequest(outfitDetailKey(id)));
      set((state) => withoutOutfits(state, selectedOutfits));
    } catch (error) {
      const apiError = getApiError(error);
      set({ error: apiError });
      throw error;
    }
  },

  // Set page
  setPage: (page: number) => {
    set({ page });
  },

  /**
   * Clear the draft AND any held preview.
   *
   * Called once when the create route mounts. It resets both halves together on
   * purpose: a preview left over from a previous visit would open the page
   * showing a render of clothes the user has not picked this time.
   */
  resetOutfitDraft: () => {
    set({
      ...initialCreationState,
      // A fresh Set/array per reset — never the module-level instances, which
      // would be shared across every draft and mutated by `toggleCreationItem`.
      creationItems: new Set<string>(),
      creationTags: [],
      ...initialPreviewState,
    });
  },

  // Set creation items
  setCreationItems: (itemIds: string[]) => {
    set({ creationItems: new Set(itemIds) });
  },

  // Toggle creation item
  toggleCreationItem: (itemId: string) => {
    const state = get();
    const newItems = new Set(state.creationItems);
    if (newItems.has(itemId)) {
      newItems.delete(itemId);
    } else {
      newItems.add(itemId);
    }
    set({ creationItems: newItems });
  },

  // Set creation name
  setCreationName: (name: string) => {
    set({ creationName: name });
  },

  // Set creation description
  setCreationDescription: (description: string) => {
    set({ creationDescription: description });
  },

  // Set creation style
  setCreationStyle: (style?: Style) => {
    set({ creationStyle: style });
  },

  // Set creation season
  setCreationSeason: (season?: Season) => {
    set({ creationSeason: season });
  },

  // Set creation tags
  setCreationTags: (tags: string[]) => {
    set({ creationTags: tags });
  },

  // Set creation occasion
  setCreationOccasion: (occasion: string) => {
    set({ creationOccasion: occasion });
  },

  /**
   * Render a look for the CURRENT draft without creating anything.
   *
   * This is the only metered spend in the create flow, and it is deliberately
   * separated from saving: the old dialog created the outfit first and then
   * fire-and-forgot a generation the user had never seen, so every save cost a
   * render whether or not the result was wanted. Here the bytes are held in
   * memory until approved, and `saveOutfitFromDraft` reuses them.
   */
  generateOutfitPreview: async (promptItems: OutfitItemInput[]) => {
    if (promptItems.length === 0) {
      set({ previewStatus: 'failed', previewError: 'Pick at least one piece first' });
      return;
    }

    const { creationItems, creationStyle } = get();
    // Captured BEFORE the await so a selection changed mid-flight is detected
    // rather than silently attributed to the render that is on its way back.
    const sourceKey = draftPreviewKey(creationItems, creationStyle);

    set({ previewStatus: 'processing', previewError: null });
    const isSignedOut = watchSignOut();

    // Same render as an auto-generated look, except that this flow shows its
    // own inline `previewError` (no toast) and never uses the source photo:
    // that "as worn" reference belongs to the upload flow.
    try {
      const { imageUrl, meta } = await renderOutfitImage(promptItems, {
        style: creationStyle,
        pose: 'standing front',
        lighting: 'studio',
        toastOnFailure: false,
      });
      if (isSignedOut()) return;
      set({
        previewStatus: 'ready',
        previewImageDataUrl: imageUrl,
        previewSourceKey: sourceKey,
        previewError: null,
        previewMeta: meta,
      });
    } catch (error) {
      if (isSignedOut()) return;
      set({
        previewStatus: 'failed',
        previewError: getApiError(error).message || 'Could not render this look',
      });
    }
  },

  discardOutfitPreview: () => {
    set({ ...initialPreviewState });
  },

  /**
   * Create the outfit and attach the already-approved bytes.
   *
   * Costs no generation. If there is no preview the outfit is still created,
   * imageless — the detail pane's "No AI look yet" state and its Generate
   * action are the first-class path for that, and auto-firing a render here
   * would reintroduce exactly the invisible spend this flow removes.
   */
  saveOutfitFromDraft: async () => {
    const state = get();
    const {
      creationItems,
      creationName,
      creationDescription,
      creationStyle,
      creationSeason,
      creationTags,
      creationOccasion,
      previewImageDataUrl,
      previewStatus,
      previewSourceKey,
    } = state;

    if (creationItems.size === 0) {
      const message = 'Please select at least one item';
      set({ error: { message } });
      throw new Error(message);
    }

    if (!creationName.trim()) {
      const message = 'Please enter a name';
      set({ error: { message } });
      throw new Error(message);
    }

    set({ isLoading: true, error: null });
    const isSignedOut = watchSignOut();

    let outfit: Outfit;
    try {
      outfit = await outfitsApi.createOutfit({
        name: creationName.trim(),
        description: creationDescription,
        item_ids: Array.from(creationItems),
        style: creationStyle,
        season: creationSeason,
        tags: creationTags,
        occasion: creationOccasion,
        is_favorite: false,
      }, skipToast);
    } catch (error) {
      if (!isSignedOut()) set({ error: getApiError(error), isLoading: false });
      throw error;
    }
    if (isSignedOut()) return outfit;

    set((current) => ({ ...withNewOutfit(current, outfit), isLoading: false }));
    // A new outfit changes list totals; drop the cached list so the next
    // read is authoritative.
    invalidateOutfitList();
    invalidateRequest(outfitDetailKey(outfit.id));

    // Nothing approved — the outfit exists without a look, on purpose. A
    // preview whose source key no longer matches the live draft must also be
    // treated as nothing approved: attaching it would ship a photo of
    // different clothes than the outfit's item_ids.
    const previewMatchesDraft =
      previewSourceKey !== null &&
      previewSourceKey === draftPreviewKey(creationItems, creationStyle);
    if (
      previewStatus !== 'ready' ||
      !previewImageDataUrl ||
      !previewMatchesDraft
    ) {
      set({ ...initialCreationState, creationItems: new Set<string>(), ...initialPreviewState });
      return outfit;
    }

    try {
      const imageFile = await dataUrlToFile(
        previewImageDataUrl,
        `outfit-${outfit.id}-preview.png`
      );

      // F1-07: one key per logical upload; every retry of this save reuses it
      // so the backend replays the original row instead of inserting a
      // duplicate outfit image when the first attempt committed but the
      // response was lost. The backend caps client_request_id at 64 chars
      // (outfits.py: `client_request_id: str = Form(None, max_length=64)`), so
      // the prefix is kept short: `pv-` + 36-char UUID + base36 timestamp +
      // 6-char random = 53 chars, always within the contract.
      const clientRequestId = `pv-${outfit.id}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
      const uploaded = await withRetry(
        () =>
          outfitsApi.uploadOutfitImage(outfit.id, imageFile, {
            isPrimary: true,
            pose: 'front',
            lighting: 'studio',
            client_request_id: clientRequestId,
          }),
        { maxRetries: 3, initialDelayMs: 1000, backoffFactor: 2 }
      );

      if (!uploaded.success || !uploaded.data) {
        throw uploaded.error || new Error('Upload failed after retries');
      }

      if (isSignedOut()) return outfit;
      const image = uploaded.data;
      // Uploading the primary look changes the outfit's images; drop the
      // cached detail + list so the next read shows the new image.
      invalidateOutfitList();
      invalidateRequest(outfitDetailKey(outfit.id));
      set((current) => withNewLook(current, outfit.id, image));
    } catch (error) {
      // The outfit is KEPT. Losing a saved outfit because its picture failed to
      // upload would be the worse outcome, and the look is regenerable from the
      // detail pane.
      logger.error('Outfit saved but preview upload failed', error);
      if (isSignedOut()) return outfit;
      set({
        error: {
          message: 'Outfit saved, but the look could not be attached. Generate it again from the outfit.',
        },
      });
    }

    set({ ...initialCreationState, creationItems: new Set<string>(), ...initialPreviewState });
    return outfit;
  },

  // Start AI generation
  startGeneration: async (
    outfitId: string,
    options: { pose?: string; variations?: number; lighting?: string; body_profile_id?: string } = {}
  ) => {
    let generationId: string | undefined;
    const isSignedOut = watchSignOut();
    set({
      error: null,
      generatingOutfits: withGenerationEntry(get().generatingOutfits, outfitId, { status: 'pending' }),
    });

    try {
      const response = await outfitsApi.generateOutfitVisualization(outfitId, options);
      generationId = response.generation_id;
      if (isSignedOut()) return;

      set({
        generationId: response.generation_id,
        // Client still does the heavy AI call next — treat as processing
        generatingOutfits: withGenerationEntry(get().generatingOutfits, outfitId, { status: 'processing' }),
      });

      // Do not poll generation status in parallel: this path generates and
      // uploads client-side, and concurrent polling can flip the job status
      // to completed/failed before the upload finishes.
      const image = await generateAndAttachLook(outfitId, {
        pose: mapPoseToPrompt(options.pose),
        lighting: options.lighting || 'studio',
        upload: {
          pose: options.pose || 'front',
          lighting: options.lighting,
          body_profile_id: options.body_profile_id,
          generation_id: response.generation_id,
          // F1-07: unique per generation, so a retried upload replays the
          // original row instead of inserting a duplicate outfit image.
          client_request_id: response.generation_id,
        },
      });
      if (!isSignedOut()) set({ generatedImageUrl: image.image_url });
    } catch (error) {
      if (isSignedOut()) return;
      const { message } = getApiError(error);
      if (generationId) {
        void outfitsApi.failOutfitGeneration(outfitId, generationId, message).catch((failureError) => {
          logger.error('Failed to persist outfit generation failure', failureError);
        });
      }
      markLookFailed(outfitId, message);
    }
  },

  // Reset generation state
  resetGeneration: () => {
    set({
      generationId: null,
      generatedImageUrl: null,
    });
  },

  // Start generation for newly created outfit (fire-and-forget, updates generatingOutfits map)
  startGenerationForNewOutfit: (outfitId: string, options?: { useSourcePhoto?: boolean }) => {
    const isSignedOut = watchSignOut();
    const { generatingOutfits, outfits } = get();
    set({
      generatingOutfits: withGenerationEntry(generatingOutfits, outfitId, { status: 'processing' }),
    });
    // Surface pill even if OutfitsPage effect has not run yet
    const name = outfits.find((o) => o.id === outfitId)?.name;
    useJobUiStore.getState().setJob({
      id: 'outfit-generate',
      label: name ? `Generating look · ${name}` : 'Generating outfit look…',
      isActive: true,
      href: '/outfits',
    });

    generateAndAttachLook(outfitId, {
      pose: 'standing front',
      lighting: 'studio',
      useSourcePhoto: options?.useSourcePhoto,
      upload: {
        pose: 'front',
        // F1-07: one key per upload, so a re-sent body cannot insert a duplicate
        // image. The backend caps it at 64 chars; `outfitId` is a 36-char UUID,
        // so the suffix is a base36 timestamp and a short random.
        client_request_id: `auto-${outfitId}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
      },
    }).catch((error) => {
      if (isSignedOut()) return;
      logger.error('Auto generation failed for outfit', outfitId, error);
      markLookFailed(outfitId, getApiError(error).message || 'Generation failed');
    });
  },

  // Clear error
  clearError: () => set({ error: null }),
}));

// ============================================================================
// SELECTORS
// ============================================================================

export const selectOutfits = (state: OutfitState) => state.outfits;
export const selectFilteredOutfits = (state: OutfitState) =>
  applyFiltersAndSort(state.outfits, state.filters, state.sortBy, state.sortOrder);
export const selectSelectedOutfit = (state: OutfitState) => state.selectedOutfit;

// ============================================================================
// HOOKS
// ============================================================================

/**
 * Hook to get all outfits
 */
export function useOutfits(): Outfit[] {
  return useOutfitStore(selectOutfits);
}

/**
 * Hook to get filtered outfits
 */
export function useFilteredOutfits(): Outfit[] {
  return useOutfitStore(useShallow(selectFilteredOutfits));
}

/**
 * Hook to get selected outfit
 */
export function useSelectedOutfit(): Outfit | null {
  return useOutfitStore(selectSelectedOutfit);
}

/**
 * Hook to check if outfit is selected
 */
export function useIsOutfitSelected(outfitId: string): boolean {
  return useOutfitStore((state) => state.selectedOutfits.has(outfitId));
}

/**
 * Hook to get creation state
 */
export function useOutfitCreation(): {
  selectedItems: Set<string>;
  name: string;
  description: string;
  style?: Style;
  season?: Season;
  tags: string[];
  occasion: string;
} {
  return useOutfitStore(
    useShallow((state) => ({
      selectedItems: state.creationItems,
      name: state.creationName,
      description: state.creationDescription,
      style: state.creationStyle,
      season: state.creationSeason,
      tags: state.creationTags,
      occasion: state.creationOccasion,
    }))
  );
}
