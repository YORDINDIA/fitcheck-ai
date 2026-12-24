/**
 * Dashboard Page
 * Overview of user's wardrobe, outfits, and recommendations.
 * Empty / partial accounts get an activation checklist first.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useClosetStore } from '../stores/wardrobeStore'
import { useOutfitStore } from '../stores/outfitStore'
import { useUserAvatar, useUserDisplayName, useCurrentUser } from '../stores/authStore'
import { useIsNearLimit, useSubscriptionStore } from '../stores/subscriptionStore'
import { useJobUiStore } from '../stores/jobUiStore'
import {
  Shirt,
  Layers,
  Sparkles,
  TrendingUp,
  Calendar,
  Plus,
  ArrowRight,
  Heart,
  Camera,
  Wand2,
  type LucideIcon,
} from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { StatCard } from '@/components/dashboard/StatCard'
import { ReferralBanner, useReferralBannerDismissal } from '@/components/dashboard/ReferralBanner'
import { GiftPriorityCard, resolveGiftPriority } from '@/components/dashboard/GiftPriorityCard'
import { ActivationChecklist } from '@/components/dashboard/ActivationChecklist'
import { BatchExtractionFlow, type ItemUploadResult } from '@/components/wardrobe/BatchExtractionFlow'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import {
  activationDismissKey,
  shouldShowActivation,
  tryOnUsedKey,
  type ActivationInput,
} from '@/lib/activation'
import type { BatchJobUiStatus } from '@/types'
import { ErrorState } from '@/components/ui/error-state'
import { thumbnailErrorFallback } from '@/hooks/useImageWithFallback'
import { getGiftDashboardSummary, type GiftDashboardSummary } from '@/api/gifts'
import { FEATURES } from '@/lib/feature-flags'
import { categoryLabel, useTranslation, formatDate } from '@/i18n'

// Message ids, not English: module scope, so resolving here would freeze the
// grid in the language active at import time. `tile` holds complete class
// names because Tailwind's JIT only finds literals. The one entry without a
// link opens the upload dialog.
const ACTIONS: { nameKey: string; descriptionKey: string; icon: LucideIcon; link?: string; tile: string }[] = [
  {
    nameKey: 'dashboard.toolAddItem',
    descriptionKey: 'dashboard.toolAddItemDescription',
    icon: Shirt,
    tile: 'bg-tint-teal-pale text-tint-teal',
  },
  {
    nameKey: 'dashboard.toolCreateOutfit',
    descriptionKey: 'dashboard.toolCreateOutfitDescription',
    icon: Layers,
    link: '/outfits/new',
    tile: 'bg-tint-violet-pale text-tint-violet',
  },
  {
    nameKey: 'dashboard.toolWhatToWear',
    descriptionKey: 'dashboard.toolWhatToWearDescription',
    icon: Sparkles,
    link: '/recommendations',
    tile: 'bg-tint-amber-pale text-tint-amber',
  },
  {
    nameKey: 'dashboard.toolTryOn',
    descriptionKey: 'dashboard.toolTryOnDescription',
    icon: Wand2,
    link: '/try-on',
    tile: 'bg-tint-teal-pale text-tint-teal',
  },
  {
    nameKey: 'dashboard.toolPhotoshoot',
    descriptionKey: 'dashboard.toolPhotoshootDescription',
    icon: Camera,
    link: '/photoshoot',
    tile: 'bg-tint-coral-pale text-tint-coral',
  },
  {
    nameKey: 'dashboard.toolCalendar',
    descriptionKey: 'dashboard.toolCalendarDescription',
    icon: Calendar,
    link: '/calendar',
    tile: 'bg-tint-blue-pale text-tint-blue',
  },
]

export default function DashboardPage() {
  const { t } = useTranslation()
  const userDisplayName = useUserDisplayName()
  const user = useCurrentUser()
  const userAvatar = useUserAvatar()
  const items = useClosetStore((state) => state.items)
  const outfits = useOutfitStore((state) => state.outfits)
  const fetchItems = useClosetStore((state) => state.fetchItems)
  const fetchOutfits = useOutfitStore((state) => state.fetchOutfits)
  const isLoadingItems = useClosetStore((state) => state.isLoading)
  const isLoadingOutfits = useOutfitStore((state) => state.isLoading)
  const itemsError = useClosetStore((state) => state.error)
  const outfitsError = useOutfitStore((state) => state.error)
  // Server-authoritative totals. The dashboard fetch is paginated (page size
  // 24), so `items.length` / `outfits.length` cap the count cards at one page.
  const closetTotalItems = useClosetStore((state) => state.totalItems)
  const outfitTotalCount = useOutfitStore((state) => state.totalOutfits)

  const [isUploadModalOpen, setIsUploadModalOpen] = useState(false)
  const setJob = useJobUiStore((s) => s.setJob)
  const clearJob = useJobUiStore((s) => s.clearJob)
  const lastBatchStatusRef = useRef<BatchJobUiStatus | null>(null)
  const navigate = useNavigate()

  const { isDismissed: isBannerDismissed, dismiss: dismissBanner } = useReferralBannerDismissal(user?.id)
  const nearLimit = useIsNearLimit()
  const isNearLimit = nearLimit.extractions || nearLimit.generations
  const [giftSummary, setGiftSummary] = useState<GiftDashboardSummary | null>(null)
  const [isGiftSummaryLoading, setIsGiftSummaryLoading] = useState(() => FEATURES.gifts)

  useEffect(() => {
    if (!FEATURES.gifts || !user?.id || !user.email_verified) {
      setGiftSummary(null)
      setIsGiftSummaryLoading(false)
      return
    }

    let active = true
    setIsGiftSummaryLoading(true)
    void getGiftDashboardSummary()
      .then((summary) => {
        if (active) setGiftSummary(summary)
      })
      .catch(() => {
        // Gifts are an optional dashboard enhancement. Fall back to referral
        // without making a summary outage block the rest of the page.
        if (active) setGiftSummary(null)
      })
      .finally(() => {
        if (active) setIsGiftSummaryLoading(false)
      })
    return () => {
      active = false
    }
  }, [user?.email_verified, user?.id])

  const giftPriority = resolveGiftPriority(giftSummary)
  const shouldShowReferralBanner =
    !giftPriority &&
    !isGiftSummaryLoading &&
    (!isBannerDismissed || isNearLimit)

  const [activationDismissed, setActivationDismissed] = useState(() => {
    try {
      return localStorage.getItem(activationDismissKey(user?.id)) === '1'
    } catch {
      return false
    }
  })

  useEffect(() => {
    try {
      setActivationDismissed(localStorage.getItem(activationDismissKey(user?.id)) === '1')
    } catch {
      setActivationDismissed(false)
    }
  }, [user?.id])

  const fetchUsage = useSubscriptionStore((s) => s.fetchUsage)

  useEffect(() => {
    // Cache-aware loads: the stores coalesce concurrent identical requests
    // and reuse fresh data, so returning to the dashboard does not re-hit
    // the network for data the wardrobe/outfits stores already hold. A
    // user-triggered refresh (pull, retry button) still forces a re-read.
    fetchItems()
    fetchOutfits()
    // Load usage so the referral banner's "near limit" urgent variant has real
    // data on a cold dashboard visit (nothing else fetches it on this route).
    void fetchUsage()
  }, [fetchItems, fetchOutfits, fetchUsage])

  const totalItems = items.length
  const totalOutfits = outfits.length
  const favoriteItems = items.filter((i) => i.is_favorite).length
  const totalWears = items.reduce((sum, item) => sum + item.usage_times_worn, 0)

  const tryOnUsed = useMemo(() => {
    try {
      return localStorage.getItem(tryOnUsedKey(user?.id)) === '1'
    } catch {
      return false
    }
    // The extra deps are intentional cache-busters: TryOnPage writes this
    // localStorage key while the dashboard is mounted, and these values changing
    // is the signal to re-read it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id, userAvatar, totalItems, totalOutfits])

  const activationInput: ActivationInput = useMemo(
    () => ({
      itemCount: totalItems,
      outfitCount: totalOutfits,
      hasAvatar: Boolean(userAvatar),
      tryOnUsed,
    }),
    [totalItems, totalOutfits, userAvatar, tryOnUsed]
  )

  // Both stores already carry a typed error that nothing rendered, so a failed
  // load left the dashboard showing a confident "0 items" instead of saying it
  // could not reach the server.
  const loadError = itemsError || outfitsError
  const isLoadingHome = isLoadingItems || isLoadingOutfits
  // Avoid flashing activation chrome for returning users while stores rehydrate.
  const dataReady = !isLoadingHome || totalItems > 0 || totalOutfits > 0
  const showActivation =
    dataReady && shouldShowActivation(activationInput, activationDismissed)
  const hasContent = totalItems > 0 || totalOutfits > 0
  const isEmpty = dataReady && !loadError && !hasContent
  // Greeting/subtext keyed off data, not loading: `isEmpty` is false while the
  // stores rehydrate, so a brand-new user would otherwise see "Welcome back"
  // for the loading flash. `isEmpty` still gates the CTA and "How it works".
  const isWelcomeEmpty = isEmpty || !hasContent

  const publishedBatchJobIdRef = useRef<string | null>(null)

  const publishBatchJob = useCallback(
    (status: BatchJobUiStatus | null, dialogOpen: boolean) => {
      lastBatchStatusRef.current = status
      if (!status) {
        if (publishedBatchJobIdRef.current) {
          clearJob(publishedBatchJobIdRef.current)
          publishedBatchJobIdRef.current = null
        }
        return
      }
      const jobId = status.jobId || 'batch-upload'
      if (dialogOpen) {
        clearJob(jobId)
        publishedBatchJobIdRef.current = jobId
        return
      }
      publishedBatchJobIdRef.current = jobId
      setJob({
        id: jobId,
        label: status.label,
        isActive: status.isProcessing || status.isGenerationRunning,
        etaSeconds: status.generationEtaSeconds,
        href: '/dashboard',
        onOpen: () => setIsUploadModalOpen(true),
      })
    },
    [clearJob, setJob]
  )

  useEffect(() => {
    publishBatchJob(lastBatchStatusRef.current, isUploadModalOpen)
  }, [isUploadModalOpen, publishBatchJob])

  const handleUploadComplete = (results: ItemUploadResult[]) => {
    if (publishedBatchJobIdRef.current) {
      clearJob(publishedBatchJobIdRef.current)
      publishedBatchJobIdRef.current = null
    }
    lastBatchStatusRef.current = null
    setIsUploadModalOpen(false)
    // Upload added items: force a fresh read so totals/checklist update.
    fetchItems(true)
    if (results.some((r) => r.success)) {
      // Stay on dashboard while activating so the checklist updates;
      // once they already have outfits, wardrobe is a better home for new items.
      if (totalOutfits > 0) {
        navigate('/wardrobe')
      }
    }
  }

  const handleDismissActivation = () => {
    try {
      localStorage.setItem(activationDismissKey(user?.id), '1')
    } catch {
      // ignore
    }
    setActivationDismissed(true)
  }

  const stats = [
    {
      name: t('dashboard.statItems'),
      value: closetTotalItems,
      icon: Shirt,
      gradient: 'teal' as const,
      link: '/wardrobe',
    },
    {
      name: t('dashboard.statOutfits'),
      value: outfitTotalCount,
      icon: Layers,
      gradient: 'violet' as const,
      link: '/outfits',
    },
    {
      name: t('dashboard.statWears'),
      value: totalWears,
      icon: TrendingUp,
      gradient: 'coral' as const,
      link: '/wardrobe',
    },
    {
      name: t('dashboard.statFavorites'),
      value: favoriteItems,
      icon: Heart,
      gradient: 'amber' as const,
      link: '/wardrobe?favorites=true',
    },
  ]

  if (loadError && totalItems === 0 && totalOutfits === 0) {
    return (
      <div className="app-page max-w-7xl">
        <ErrorState
          title={t('dashboard.loadErrorTitle')}
          // Friendly copy only: the store error can carry backend detail (SQL
          // function names, migration numbers) that must not reach the UI.
          description={t('dashboard.loadErrorBody')}
          onRetry={() => {
            // Explicit user retry: force a fresh read.
            void fetchItems(true)
            void fetchOutfits(true)
          }}
        />
      </div>
    )
  }

  return (
    <div className="app-page max-w-7xl">
      {/* Welcome header */}
      <div className="mb-3 md:mb-4">
        <h1 className="text-xl md:text-3xl font-bold text-foreground">
          {isWelcomeEmpty
            ? t('dashboard.welcome', { name: userDisplayName })
            : t('dashboard.welcomeBack', { name: userDisplayName })}
        </h1>
        <p className="mt-1 md:mt-2 text-xs md:text-base text-muted-foreground">
          {isWelcomeEmpty ? t('dashboard.emptySubtitle') : t('dashboard.subtitle')}
        </p>
        {isEmpty && (
          <Button className="mt-4 w-full sm:w-auto" onClick={() => setIsUploadModalOpen(true)}>
            <Plus className="h-4 w-4 me-2" />
            {t('dashboard.addFirstPhotos')}
          </Button>
        )}
      </div>

      {/* A gift that waits to be claimed comes first; offers to invite others come last. */}
      {giftPriority?.incoming && (
        <div className="mb-3 md:mb-4">
          <GiftPriorityCard incoming={giftPriority.incoming} incomingCount={giftPriority.incomingCount} />
        </div>
      )}

      {/* Activation — primary surface for new / partial accounts */}
      {showActivation && (
        <div className="mb-3 md:mb-4">
          <ActivationChecklist
            input={activationInput}
            onAddItems={() => setIsUploadModalOpen(true)}
            onCreateOutfit={() => navigate('/outfits/new')}
            onAddAvatar={() => navigate('/profile?tab=account')}
            onTryOn={() => navigate('/try-on')}
            onDismiss={handleDismissActivation}
          />
        </div>
      )}

      {/* How it works — empty accounts only */}
      {isEmpty && (
        <div className="mb-3 md:mb-4 rounded-xl border border-border bg-muted/20 px-4 py-3 md:px-6">
          <h2 className="text-sm font-semibold text-foreground mb-2">{t('dashboard.howItWorks')}</h2>
          <ol className="space-y-2 text-sm text-muted-foreground">
            <li>
              <span className="font-medium text-foreground">{t('dashboard.stepUpload')}</span>{' — '}
              {t('dashboard.stepUploadBody')}
            </li>
            <li>
              <span className="font-medium text-foreground">{t('dashboard.stepExtract')}</span>{' — '}
              {t('dashboard.stepExtractBody')}
            </li>
            <li>
              <span className="font-medium text-foreground">{t('dashboard.stepOutfit')}</span>{' — '}
              {t('dashboard.stepOutfitBody')}
            </li>
          </ol>
        </div>
      )}

      {/* Stats — de-emphasize when empty */}
      {!isEmpty && (
        <div className="mb-3 grid grid-cols-2 gap-3 md:mb-4 xl:grid-cols-4">
          {stats.map((stat) => (
            <StatCard
              key={stat.name}
              name={stat.name}
              value={stat.value}
              icon={stat.icon}
              gradient={stat.gradient}
              link={stat.link}
              isLoading={isLoadingItems || isLoadingOutfits}
            />
          ))}
        </div>
      )}

      {/* Recent activity — only when there is something to show */}
      {totalItems > 0 && (
        <section className="mb-4 md:mb-6" aria-labelledby="dashboard-recent">
          <h2 id="dashboard-recent" className="mb-2 px-1 text-base md:text-lg font-semibold text-foreground">
            {t('dashboard.recentItems')}
          </h2>
          <div className="grid rounded-xl border border-border bg-card p-1.5 shadow-pressed md:p-2 lg:grid-cols-3">
            {items.slice(0, 3).map((item) => (
              <Link
                key={item.id}
                to={`/wardrobe/${item.id}`}
                className={cn(
                  'flex items-center p-2.5 md:p-3 rounded-xl',
                  'hover:bg-accent/50 transition-colors',
                  'touch-target group'
                )}
              >
                {item.images.length > 0 ? (
                  <img loading="lazy" decoding="async"
                    src={item.images[0].thumbnail_url || item.images[0].image_url}
                    onError={thumbnailErrorFallback(item.images[0].image_url)}
                    alt={item.name}
                    className="h-12 w-12 md:h-14 md:w-14 rounded-lg bg-card object-contain"
                  />
                ) : (
                  <div className="h-12 w-12 md:h-14 md:w-14 rounded-lg bg-muted flex items-center justify-center">
                    <Shirt className="h-5 w-5 md:h-6 md:w-6 text-muted-foreground" />
                  </div>
                )}
                <div className="ms-3 md:ms-4 flex-1 min-w-0">
                  <p className="text-sm font-medium text-foreground truncate">{item.name}</p>
                  {/* Canonical value is English and stays English; only the
                      word on screen is translated. `capitalize` is dropped
                      because it is not locale-aware — the message carries its
                      own capitalization per language. */}
                  <p className="text-xs md:text-sm text-muted-foreground">
                    {categoryLabel(t, item.category)}
                  </p>
                </div>
                <div className="ms-3 flex items-center gap-2">
                  <span className="hidden sm:inline lg:hidden 2xl:inline text-xs text-muted-foreground shrink-0">
                    {formatDate(item.created_at)}
                  </span>
                  <ArrowRight className="h-4 w-4 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
                </div>
              </Link>
            ))}
          </div>
        </section>
      )}

      <section className="mb-4 md:mb-6" aria-labelledby="dashboard-actions">
        <h2 id="dashboard-actions" className="mb-2 px-1 text-base md:text-lg font-semibold text-foreground">
          {t('dashboard.quickActions')}
        </h2>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 md:gap-3 xl:grid-cols-6">
          {ACTIONS.map((action) => {
            const className = cn(
              'flex flex-col gap-2 rounded-xl border border-border bg-card p-3 text-start md:p-4',
              'card-interactive',
              'touch-target'
            )
            const content = (
              <>
                <span className={cn('flex h-9 w-9 items-center justify-center rounded-xl', action.tile)}>
                  <action.icon className="h-5 w-5" aria-hidden="true" />
                </span>
                <span>
                  <span className="block text-sm font-semibold text-foreground">{t(action.nameKey)}</span>
                  <span className="line-clamp-2 text-xs text-muted-foreground">{t(action.descriptionKey)}</span>
                </span>
              </>
            )
            return action.link ? (
              <Link key={action.nameKey} to={action.link} className={className}>
                {content}
              </Link>
            ) : (
              <button
                key={action.nameKey}
                type="button"
                className={className}
                onClick={() => setIsUploadModalOpen(true)}
              >
                {content}
              </button>
            )
          })}
        </div>
      </section>

      {giftPriority?.allowance && <GiftPriorityCard allowance={giftPriority.allowance} />}

      {shouldShowReferralBanner && (
        <ReferralBanner variant={isNearLimit ? 'urgent' : 'default'} onDismiss={dismissBanner} />
      )}

      <BatchExtractionFlow
        isOpen={isUploadModalOpen}
        onClose={() => setIsUploadModalOpen(false)}
        onUploadComplete={handleUploadComplete}
        onRequestOpen={() => setIsUploadModalOpen(true)}
        onJobStatusChange={(status) => publishBatchJob(status, isUploadModalOpen)}
      />
    </div>
  )
}
