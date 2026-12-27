import { useRef, useState } from 'react'
import { Check, Clock3, X } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { PinGrid } from '@/components/wardrobe/pin-grid'
import type { SocialImportItem, SocialImportPhoto } from '@/types'
import { useTranslation } from '@/i18n'

type EditableField = 'name' | 'category' | 'colors' | 'material'

/** What a field's text means to the server; two texts with the same value are no edit. */
function parseField(field: EditableField, text: string, item: SocialImportItem) {
  if (field === 'colors') return text.split(',').map((c) => c.trim()).filter(Boolean)
  return text.trim() || (field === 'category' ? item.category : null)
}

interface SocialImportQueueReviewProps {
  awaitingPhoto?: SocialImportPhoto | null
  bufferedPhoto?: SocialImportPhoto | null
  processingPhoto?: SocialImportPhoto | null
  onApprove: () => Promise<void>
  onReject: () => Promise<void>
  /** Rejects when the edit was not saved. */
  onItemUpdate: (photoId: string, itemId: string, updates: Record<string, unknown>) => Promise<void>
}

export function SocialImportQueueReview({
  awaitingPhoto,
  bufferedPhoto,
  processingPhoto,
  onApprove,
  onReject,
  onItemUpdate,
}: SocialImportQueueReviewProps) {
  const { t } = useTranslation()
  const [isDeciding, setIsDeciding] = useState(false)
  // The last value sent per field: the item prop only catches up after a refresh.
  const sent = useRef(new Map<string, string>())
  // The last edit per field that is still being saved; it waits for those before it.
  const pendingEdits = useRef(new Map<string, Promise<void>>())
  // Per field that could not be saved: sends its text again.
  const failedEdits = useRef(new Map<string, () => void>())

  if (!awaitingPhoto) {
    return (
      <div className="rounded-lg border border-border p-6 text-center text-sm text-muted-foreground">
        {t('extract.awaitingReview')}
      </div>
    )
  }

  const saveField = (item: SocialImportItem, field: EditableField, text: string) => {
    const key = `${awaitingPhoto.id}:${item.id}:${field}`
    const value = parseField(field, text, item)
    const wire = JSON.stringify(value)
    const failed = failedEdits.current.delete(key)
    const current = sent.current.get(key) ?? JSON.stringify(item[field] || (field === 'colors' ? [] : null))
    // After a failure the server may hold either value, so also the old text is sent.
    if (wire === current && !failed) return

    const send = () => {
      failedEdits.current.delete(key)
      sent.current.set(key, wire)
      const save = () => onItemUpdate(awaitingPhoto.id, item.id, { [field]: value })
      const isNewest = () => pendingEdits.current.get(key) === edit
      const edit: Promise<void> = (pendingEdits.current.get(key)?.then(save) ?? save())
        .catch(() => {
          if (!isNewest()) return
          sent.current.delete(key)
          failedEdits.current.set(key, send)
        })
        .finally(() => {
          if (isNewest()) pendingEdits.current.delete(key)
        })
      pendingEdits.current.set(key, edit)
    }
    send()
  }

  // An item an earlier approval saved is final: its edit can never succeed, so it must not hold up Approve.
  const openItems = awaitingPhoto.items.filter((item) => item.status !== 'saved')
  const failedHere = () =>
    [...failedEdits.current]
      .filter(([key]) => openItems.some((item) => key.startsWith(`${awaitingPhoto.id}:${item.id}:`)))
      .map(([, send]) => send)

  /** The click that blurs a field comes before that field's edit is saved. */
  const decide = async (action: () => Promise<void>, needsEdits: boolean) => {
    setIsDeciding(true)
    try {
      if (needsEdits) failedHere().forEach((send) => send())
      await Promise.all(pendingEdits.current.values())
      if (needsEdits && failedHere().length > 0) return
      await action()
    } finally {
      setIsDeciding(false)
    }
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded-md border border-border bg-surface-soft p-4">
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-semibold text-foreground">{t('extract.awaitingConfirmation')}</p>
            <Badge>Photo #{awaitingPhoto.ordinal}</Badge>
          </div>

          <img loading="lazy" decoding="async"
            src={awaitingPhoto.source_thumb_url || awaitingPhoto.source_photo_url}
            alt={`Social import #${awaitingPhoto.ordinal} awaiting confirmation`}
            className="h-auto w-full rounded-md object-contain bg-card"
          />

          <PinGrid className="columns-1 sm:columns-2 md:columns-2 lg:columns-2 xl:columns-2 2xl:columns-2">
            {awaitingPhoto.items.map((item) => (
              <div key={item.id} className="rounded-md border border-border bg-background p-3">
                {/* A new key shows what was saved instead of an edit that came too late. */}
                <fieldset key={String(item.status === 'saved')} disabled={item.status === 'saved'} className="min-w-0">
                  <div className="grid gap-2 sm:grid-cols-2">
                    <Input
                      defaultValue={item.name || ''}
                      placeholder={t('extract.itemName')}
                      onBlur={(e) => saveField(item, 'name', e.target.value)}
                    />
                    <Input
                      defaultValue={item.category}
                      placeholder={t('filters.category')}
                      onBlur={(e) => saveField(item, 'category', e.target.value)}
                    />
                  </div>

                  <div className="mt-2 grid gap-2 sm:grid-cols-2">
                    <Input
                      defaultValue={(item.colors || []).join(', ')}
                      placeholder={t('extract.colorsCommaSeparated')}
                      onBlur={(e) => saveField(item, 'colors', e.target.value)}
                    />
                    <Input
                      defaultValue={item.material || ''}
                      placeholder={t('extract.material')}
                      onBlur={(e) => saveField(item, 'material', e.target.value)}
                    />
                  </div>
                </fieldset>

                {item.generated_image_url ? (
                  <img loading="lazy" decoding="async"
                    src={item.generated_image_url}
                    alt={item.name || item.category}
                    className="mt-2 h-auto w-full rounded-md bg-card object-contain"
                  />
                ) : (
                  <div className="mt-2 rounded-md border border-dashed border-border p-3 text-xs text-muted-foreground">
                    Generation unavailable: {item.generation_error || 'Unknown error'}
                  </div>
                )}
              </div>
            ))}
          </PinGrid>

          <div className="flex flex-wrap justify-end gap-2 pt-2">
            <Button variant="outline" disabled={isDeciding} onClick={() => void decide(onReject, false)}>
              <X className="me-2 h-4 w-4" />
              {t('extract.reject')}
            </Button>
            <Button disabled={isDeciding} onClick={() => void decide(onApprove, true)}>
              <Check className="me-2 h-4 w-4" />
              {t('extract.approveAndSave')}
            </Button>
          </div>
        </div>

        <div className="space-y-3 rounded-md border border-border bg-surface-soft p-4">
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-semibold text-foreground">{t('extract.nextInBackground')}</p>
            {bufferedPhoto ? (
              <Badge variant="secondary">{t('extract.statusReady')}</Badge>
            ) : processingPhoto ? (
              <Badge variant="outline" className="gap-1">
                <Clock3 className="h-3.5 w-3.5" />
                {t('extract.processing')}
              </Badge>
            ) : (
              <Badge variant="outline">{t('extract.waiting')}</Badge>
            )}
          </div>

          {bufferedPhoto ? (
            <div className="space-y-2">
              <img loading="lazy" decoding="async"
                src={bufferedPhoto.source_thumb_url || bufferedPhoto.source_photo_url}
                alt={`Social import #${bufferedPhoto.ordinal} queued`}
                className="h-auto w-full rounded-md bg-card object-contain"
              />
              <p className="text-xs text-muted-foreground">
                Photo #{bufferedPhoto.ordinal} is fully ready and will appear immediately after approval/rejection.
              </p>
            </div>
          ) : processingPhoto ? (
            <div className="space-y-2">
              <img loading="lazy" decoding="async"
                src={processingPhoto.source_thumb_url || processingPhoto.source_photo_url}
                alt={`Social import #${processingPhoto.ordinal} processing`}
                className="h-auto w-full rounded-md bg-card object-contain opacity-80"
              />
              <p className="text-xs text-muted-foreground">Photo #{processingPhoto.ordinal} is currently being processed.</p>
            </div>
          ) : (
            <div className="rounded-md border border-dashed border-border p-4 text-xs text-muted-foreground">
              No secondary photo yet. The queue will fill automatically as discovery and processing continue.
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default SocialImportQueueReview
