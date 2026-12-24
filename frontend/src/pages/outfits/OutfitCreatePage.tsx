/**
 * Create Outfit — a page, not a dialog.
 *
 * The old `OutfitCreateDialog` saved first and THEN fire-and-forgot an AI
 * generation the user had never seen, so every save silently cost a render.
 * Here the order is inverted: draft, render, LOOK at it, then save. The
 * approved bytes are what gets uploaded, so approving costs nothing further.
 *
 * The stage is one fixed frame that carries three states in sequence —
 * empty, then a live collage of the chosen pieces, then the render — so the
 * layout never jumps and you can see the outfit before you pay for it.
 *
 * Phones cannot show the closet and the stage at once, so there the page is the
 * closet and `?step=look` puts the stage, the details and the actions in the
 * detail sheet. It lives in the URL so the back gesture returns to the pieces
 * instead of dropping the draft.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'

import { MasterDetailLayout } from '@/components/layout/MasterDetailLayout'
import { Button } from '@/components/ui/button'
import { getAvailableItems } from '@/api/outfits'
import type { OutfitItemInput } from '@/api/ai'
import { getApiError } from '@/lib/errors'
import { logger } from '@/lib/logger'
import { useOutfitStore } from '@/stores/outfitStore'
import { useToast } from '@/components/ui/use-toast'
import { useElapsedSeconds } from '@/hooks/useElapsedSeconds'
import { useIsSplitViewport } from '@/hooks/useMediaQuery'

import {
  OutfitMetaBar,
  type OutfitMetaBarProps,
} from '@/components/outfits/create/OutfitMetaBar'
import { OutfitSelectionTray } from '@/components/outfits/create/OutfitSelectionTray'
import { OutfitItemRails } from '@/components/outfits/create/OutfitItemRails'
import { OutfitPreviewStage } from '@/components/outfits/create/OutfitPreviewStage'
import { compareCategories, type AvailableItem } from '@/components/outfits/create/constants'
import { useTranslation } from '@/i18n'

export default function OutfitCreatePage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { toast } = useToast()
  const location = useLocation()
  const [searchParams, setSearchParams] = useSearchParams()
  const isSplit = useIsSplitViewport()

  const [available, setAvailable] = useState<AvailableItem[]>([])
  const [itemsLoading, setItemsLoading] = useState(true)
  const [itemsError, setItemsError] = useState<string | null>(null)
  const [isSaving, setIsSaving] = useState(false)
  const [savedId, setSavedId] = useState<string | null>(null)

  const {
    creationItems,
    creationName,
    creationDescription,
    creationStyle,
    creationSeason,
    creationTags,
    creationOccasion,
    previewStatus,
    previewImageDataUrl,
    previewError,
    previewSourceKey,
  } = useOutfitStore()

  const {
    resetOutfitDraft,
    setCreationItems,
    toggleCreationItem,
    setCreationName,
    setCreationDescription,
    setCreationStyle,
    setCreationSeason,
    setCreationTags,
    setCreationOccasion,
    generateOutfitPreview,
    discardOutfitPreview,
    saveOutfitFromDraft,
  } = useOutfitStore.getState()

  // A draft is per-visit. Reset once on mount, then honour `?items=` — the
  // Recommendations page hands its chosen pieces over this way, which is what
  // stops "Save as outfit" from silently arriving empty.
  const prefill = searchParams.get('items')
  const mountedRef = useRef(false)
  useEffect(() => {
    if (!mountedRef.current) {
      mountedRef.current = true
      resetOutfitDraft()
    }
    // F2b-08: a same-session navigation to /outfits/new?items=… lands on the
    // ALREADY-MOUNTED page, so the old empty-deps effect never re-applied the
    // new prefill. Re-apply whenever the param changes — but only when it
    // differs from the current selection, so a mid-edit draft is preserved.
    const ids = prefill ? prefill.split(',').map((s) => s.trim()).filter(Boolean) : []
    if (ids.length === 0) return
    const current = useOutfitStore.getState().creationItems
    const same = ids.length === current.size && ids.every((id) => current.has(id))
    if (same) return
    setCreationItems(ids)
  }, [prefill, resetOutfitDraft, setCreationItems])

  const isLookStep = searchParams.get('step') === 'look'
  // The step a tap has asked for until it is shown. On a slow phone a second tap
  // comes before that, and must not add another entry or go back once more.
  const requestedStepRef = useRef<'look' | 'closet' | null>(null)
  useEffect(() => {
    if (requestedStepRef.current === (isLookStep ? 'look' : 'closet')) requestedStepRef.current = null
  }, [isLookStep])
  const openLook = () => {
    if (requestedStepRef.current === 'look') return
    requestedStepRef.current = 'look'
    setSearchParams(
      (params) => {
        params.set('step', 'look')
        return params
      },
      { state: { closetBelow: true } }
    )
  }
  const dropLookStep = () =>
    setSearchParams(
      (params) => {
        params.delete('step')
        return params
      },
      { replace: true }
    )
  // Goes back when openLook pushed the step: replacing it would leave a second
  // closet entry, and with it a Back press that does nothing.
  const closeLook = () => {
    if (!location.state?.closetBelow) return dropLookStep()
    if (requestedStepRef.current === 'closet') return
    requestedStepRef.current = 'closet'
    navigate(-1)
  }

  // A reload empties the draft, so there is no look to return to.
  useEffect(() => {
    if (isLookStep) closeLook()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- arrival only
  }, [])

  // Closes the look step first, so that the outfit takes the place of the create
  // page itself and Back leads to where the person came from.
  useEffect(() => {
    if (!savedId) return
    if (isLookStep) closeLook()
    else navigate(`/outfits/${savedId}`, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps -- one move per step
  }, [savedId, isLookStep])

  const loadItems = useCallback(async () => {
    setItemsLoading(true)
    setItemsError(null)
    try {
      const items = await getAvailableItems()
      setAvailable(items)
    } catch (error) {
      logger.error('Failed to load available items', error)
      setItemsError(getApiError(error).message || 'Could not load your closet')
    } finally {
      setItemsLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadItems()
  }, [loadItems])

  // `?items=` may name an old piece that the capped closet list leaves out, or a
  // deleted one: look the missing pieces up, and drop those that do not exist.
  // When that fails, Retry loads the closet again and with it repeats the lookup.
  useEffect(() => {
    if (itemsLoading || itemsError) return
    const missing = [...creationItems].filter((id) => !available.some((item) => item.id === id))
    if (missing.length === 0) return
    let isStale = false
    getAvailableItems(missing)
      .then((rows) => {
        if (isStale) return
        const found = rows.filter((item) => missing.includes(item.id))
        setAvailable((items) => [...items, ...found])
        setCreationItems(
          [...creationItems].filter((id) => !missing.includes(id) || found.some((item) => item.id === id))
        )
      })
      .catch((error) => {
        if (isStale) return
        logger.warn('Failed to look up the chosen pieces', error)
        setItemsError(getApiError(error).message || 'Could not load your closet')
      })
    return () => {
      isStale = true
    }
  }, [available, creationItems, itemsError, itemsLoading, setCreationItems])

  const selectedItems = useMemo(
    () =>
      available
        .filter((item) => creationItems.has(item.id))
        .sort((a, b) => compareCategories(a.category, b.category)),
    [available, creationItems]
  )

  const isRendering = previewStatus === 'processing'
  const elapsedSeconds = useElapsedSeconds(isRendering)

  // A look generated from different clothes is not a preview of this draft.
  const currentKey = `${[...creationItems].sort().join(',')}|${creationStyle || 'casual'}`
  const isStale = previewStatus === 'ready' && previewSourceKey !== null && previewSourceKey !== currentKey

  // The save sends every chosen id, so wait until each one is known and shown.
  const isComplete = selectedItems.length > 0 && selectedItems.length === creationItems.size
  const canRender = isComplete && !isRendering && !isSaving
  const canSave = creationName.trim().length > 0 && canRender

  const handleGenerate = useCallback(async () => {
    // `item_id` is load-bearing: the backend resolves the item's stored image
    // server-side and sends it to the model as a garment reference. Without it
    // the render invents a lookalike from the text attributes instead of
    // reproducing the real piece — the preview would depict clothes the user
    // does not own. Mirrors `startGeneration` / `startGenerationForNewOutfit`.
    const promptItems: OutfitItemInput[] = selectedItems.map((item) => ({
      item_id: item.id,
      name: item.name,
      category: item.category,
      colors: item.colors,
    }))
    await generateOutfitPreview(promptItems)
  }, [generateOutfitPreview, selectedItems])

  const handleSave = async () => {
    setIsSaving(true)
    try {
      const outfit = await saveOutfitFromDraft()
      toast({ title: 'Outfit saved' })
      setSavedId(outfit.id)
    } catch (error) {
      toast({
        title: 'Could not save this outfit',
        description: getApiError(error).message,
        variant: 'destructive',
      })
      setIsSaving(false)
    }
  }

  const metaProps: OutfitMetaBarProps = {
    name: creationName,
    onNameChange: setCreationName,
    style: creationStyle,
    onStyleChange: setCreationStyle,
    season: creationSeason,
    onSeasonChange: setCreationSeason,
    occasion: creationOccasion,
    onOccasionChange: setCreationOccasion,
    tags: creationTags,
    onTagsChange: setCreationTags,
    description: creationDescription,
    onDescriptionChange: setCreationDescription,
    disabled: isSaving,
  }

  const metaBar = <OutfitMetaBar {...metaProps} />

  const list = (
    <div className="flex flex-col gap-lg">
      {isSplit && (
        <>
          {metaBar}
          <OutfitSelectionTray
            items={selectedItems}
            onRemove={toggleCreationItem}
            disabled={isSaving}
          />
        </>
      )}
      <OutfitItemRails
        items={available}
        selectedIds={creationItems}
        onToggle={toggleCreationItem}
        isLoading={itemsLoading}
        error={itemsError}
        onRetry={() => void loadItems()}
        disabled={isSaving}
      />
      {!isSplit && selectedItems.length > 0 && (
        <div className="sticky bottom-[calc(var(--bottom-nav-height)+var(--safe-area-bottom))] z-20 -mx-4 flex items-center gap-sm border-t border-border bg-background px-4 py-2">
          <OutfitSelectionTray
            compact
            items={selectedItems}
            onRemove={toggleCreationItem}
            disabled={isSaving}
          />
          <Button onClick={openLook}>{t('common.continue')}</Button>
        </div>
      )}
    </div>
  )

  const detail = (
    <>
      <OutfitPreviewStage
        items={selectedItems}
        status={previewStatus}
        previewImageUrl={previewImageDataUrl}
        previewError={previewError}
        isStale={isStale}
        elapsedSeconds={elapsedSeconds}
        outfitName={creationName}
      />
      {/* p-1 leaves the fields' focus rings unclipped by the sheet's scroller. */}
      {!isSplit && <div className="-mx-1 mt-md px-1">{metaBar}</div>}
    </>
  )

  // One filled primary only. The secondary paths are tertiary text buttons —
  // a filled/outlined pair is a template, not a hierarchy.
  const hasLook = previewStatus === 'ready' && !!previewImageDataUrl
  const detailFooter = (
    <div className="flex flex-col gap-sm">
      {hasLook ? (
        <Button className="w-full" onClick={() => void handleSave()} disabled={!canSave}>
          {isSaving ? 'Saving…' : 'Save outfit'}
        </Button>
      ) : (
        <Button className="w-full" onClick={() => void handleGenerate()} disabled={!canRender}>
          {isRendering ? `Rendering… (${elapsedSeconds}s elapsed)` : 'Generate preview'}
        </Button>
      )}

      <div className="flex flex-wrap items-center justify-between gap-sm">
        {hasLook ? (
          <>
            <Button
              variant="tertiary"
              onClick={() => void handleGenerate()}
              disabled={!canRender}
            >
              {t('outfits.generateAgain')}
            </Button>
            <Button variant="tertiary" onClick={discardOutfitPreview} disabled={isSaving}>
              {t('outfits.discardLook')}
            </Button>
          </>
        ) : (
          <Button
            variant="tertiary"
            onClick={() => void handleSave()}
            disabled={!canSave}
            title="Creates the outfit with no AI look. You can generate one later."
          >
            {t('outfits.saveWithoutPreview')}
          </Button>
        )}
      </div>

      <p className="type-body-sm text-muted-foreground">
        {hasLook
          ? 'Saving attaches this look. It costs nothing further.'
          : 'Each preview uses one generation.'}
      </p>
    </div>
  )

  return (
    <div className="app-page max-w-7xl">
      <div className="mb-lg flex items-center justify-between gap-md">
        <h1 className="type-heading-xl text-foreground">{t('outfits.create')}</h1>
        <Button variant="tertiary" onClick={() => navigate('/outfits')} disabled={isSaving}>
          {t('common.cancel')}
        </Button>
      </div>

      <MasterDetailLayout
        list={list}
        detail={detail}
        detailFooter={detailFooter}
        isDetailOpen={isSplit || (selectedItems.length > 0 && isLookStep)}
        onCloseDetail={() => (isSplit ? navigate('/outfits') : closeLook())}
        detailTitle="Outfit preview"
      />
    </div>
  )
}
