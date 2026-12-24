import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { beforeEach, describe, expect, it } from 'vitest'

import type { AdminStorageCleanupResponse } from '@/features/ops/api/ops'
import { StoragePage } from '@/features/ops/pages/StoragePage'
import { useSessionStore } from '@/shared/stores/sessionStore'
import { server } from '@/test/msw/server'
import { renderWithProviders } from '@/test/utils'

async function openCleanup(count: number, result: AdminStorageCleanupResponse) {
  server.use(
    http.get('*/api/v1/admin/ops/storage', () =>
      HttpResponse.json({
        bucket: 'preview-temp',
        count,
        scanned_keys: count,
        total_bytes: 2048,
        truncated: false,
        oldest: null,
        newest: null,
        items: [],
      }),
    ),
    http.delete('*/api/v1/admin/ops/storage/temp', () => HttpResponse.json(result)),
  )
  renderWithProviders(<StoragePage />)
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: 'Clean temp files' }))
  return { user, dialog: within(await screen.findByRole('dialog')) }
}

describe('StoragePage cleanup', () => {
  beforeEach(() => {
    useSessionStore.setState({ status: 'authed', permissions: ['*'] })
  })

  it.each([
    [12, '12'],
    [7000, '5,000'],
  ])('announces %i temp files as at most %s and says what is kept', async (count, shown) => {
    const { dialog } = await openCleanup(count, {
      deleted: 1,
      bytes_freed: 1024,
      remaining: 0,
      truncated: false,
    })
    expect(dialog.getByRole('button', { name: `Clean up to ${shown} files` })).toBeInTheDocument()
    expect(dialog.getByText(new RegExp(`Delete up to ${shown} temp files`))).toHaveTextContent(
      'Files from the last 24 hours and files still in use are kept.',
    )
  })

  it.each([
    ['some files were kept', { deleted: 3, remaining: 0, truncated: false }, /^Deleted 3 objects/, false],
    ['everything was kept', { deleted: 0, bytes_freed: 0, remaining: 0, truncated: false }, /^Nothing to delete/, false],
    ['more can be deleted', { deleted: 5000, remaining: 40, truncated: true }, /^Deleted 5,000/, true],
  ])('when %s, asks for another run only if one would help', async (_name, result, text, again) => {
    const { user, dialog } = await openCleanup(7000, { bytes_freed: 1024, ...result })
    await user.click(dialog.getByRole('button', { name: /^Clean/ }))

    const toast = await screen.findByText(text)
    expect(/run cleanup again/.test(toast.textContent ?? '')).toBe(again)
    expect(toast.closest('[data-sonner-toast]')).toHaveAttribute('data-type', 'success')
  })

  it.each([
    ['none, from a server that counts them', { deleted: 0, bytes_freed: 0, failed: 12 }, /^No files could/],
    ['none, from one that does not', { deleted: 0, bytes_freed: 1024, failed: null }, /^No files could/],
    ['none, with more waiting', { deleted: 0, bytes_freed: 0, failed: 9, truncated: true }, /^No files could/],
    ['some', { deleted: 1200, bytes_freed: 1024, failed: 1100 }, /^Deleted 1,200 .* 1 KB\. 1,100 files could not/],
    ['some, with more waiting', { deleted: 2, bytes_freed: 1024, failed: 1, truncated: true }, /^Deleted 2 .* 1 files? could not/],
  ])('shows an error when storage deleted %s', async (_name, result, text) => {
    const { user, dialog } = await openCleanup(7000, { remaining: 0, truncated: false, ...result })
    await user.click(dialog.getByRole('button', { name: /^Clean/ }))

    const toast = await screen.findByText(text)
    expect(toast.closest('[data-sonner-toast]')).toHaveAttribute('data-type', 'error')
    expect(screen.queryByText(/^Nothing to delete/)).not.toBeInTheDocument()
  })

  const PART = 'Only part of the bucket was checked.'
  it.each([
    ['nothing was found', { deleted: 0 }, /^Nothing to delete/, 'warning'],
    ['files were deleted', { deleted: 2 }, /^Deleted 2/, 'warning'],
    ['a new run reaches further', { deleted: 2, truncated: true }, /^Deleted 2 .*again/, 'success'],
    ['every delete failed', { deleted: 0, failed: 3 }, /^No files could/, 'error'],
  ])('says that the scan was cut short when %s', async (_name, result, text, type) => {
    const answer = { bytes_freed: 0, remaining: 0, truncated: false, failed: 0, ...result }
    const { user, dialog } = await openCleanup(12, { ...answer, scan_truncated: true })
    await user.click(dialog.getByRole('button', { name: /^Clean/ }))

    const toast = await screen.findByText(text)
    expect(toast).toHaveTextContent(PART)
    expect(toast.closest('[data-sonner-toast]')).toHaveAttribute('data-type', type)
  })

  it.each([false, null, undefined])('does not say so when scan_truncated is %s', async (value) => {
    const { user, dialog } = await openCleanup(12, {
      deleted: 0,
      bytes_freed: 0,
      remaining: 0,
      truncated: false,
      failed: 0,
      ...(value === undefined ? {} : { scan_truncated: value }),
    })
    await user.click(dialog.getByRole('button', { name: /^Clean/ }))
    const toast = await screen.findByText(/^Nothing to delete/)
    expect(toast).not.toHaveTextContent(PART)
    expect(toast.closest('[data-sonner-toast]')).toHaveAttribute('data-type', 'success')
  })

  it('a server that reports no failures means the rest was kept', async () => {
    const { user, dialog } = await openCleanup(12, {
      deleted: 0,
      bytes_freed: 1024,
      remaining: 0,
      truncated: false,
      failed: 0,
    })
    await user.click(dialog.getByRole('button', { name: /^Clean/ }))
    expect(await screen.findByText(/^Nothing to delete/)).toBeInTheDocument()
  })
})
