import { QueryClientProvider, useQuery } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { createElement, type ReactNode } from 'react'
import { beforeEach, describe, expect, it } from 'vitest'

import { userKeys, usePatchUser } from '@/features/users/api/users'
import { apiGet } from '@/shared/api/client'
import { clearTokens, setTokens } from '@/shared/api/tokens'
import { queryClient } from '@/shared/lib/queryClient'
import { useSessionStore } from '@/shared/stores/sessionStore'
import { server } from '@/test/msw/server'

const token = (sub: string) => `x.${btoa(JSON.stringify({ sub }))}.x`
const pair = (sub: string) => ({ access_token: token(sub), refresh_token: `refresh-${sub}` })
const wrapper = ({ children }: { children: ReactNode }) =>
  createElement(QueryClientProvider, { client: queryClient }, children)

function gate() {
  let release = (): void => undefined
  const wait = new Promise<void>((resolve) => {
    release = resolve
  })
  return { wait, release: () => release() }
}

const announce = () =>
  window.dispatchEvent(new StorageEvent('storage', { key: 'fitcheck_admin_tokens' }))

/** Every way in which the admin shown by this tab goes away. */
const changes: [string, () => Promise<unknown>][] = [
  ['signs out', () => Promise.resolve(useSessionStore.getState().logout())],
  ['is idle for too long', () => Promise.resolve(useSessionStore.getState().logout('idle'))],
  [
    'is refused by the server',
    () => Promise.resolve(window.dispatchEvent(new CustomEvent('session:unauthorized'))),
  ],
  [
    'signs out in another tab',
    () => {
      clearTokens()
      announce()
      return useSessionStore.getState().bootstrap()
    },
  ],
  [
    'is replaced in another tab',
    () => {
      setTokens(pair('admin_2'))
      announce()
      return useSessionStore.getState().bootstrap()
    },
  ],
]

describe('the query cache belongs to one admin', () => {
  beforeEach(async () => {
    queryClient.clear()
    server.use(
      http.get('*/api/v1/admin/me', ({ request }) => {
        const id = request.headers.get('authorization')?.includes(token('admin_2'))
          ? 'admin_2'
          : 'admin_1'
        return HttpResponse.json({ user: { id, email: id }, role: 'ops', permissions: ['*'] })
      }),
    )
    setTokens(pair('admin_1'))
    await useSessionStore.getState().bootstrap()
    expect(useSessionStore.getState().user?.id).toBe('admin_1')
  })

  it.each(changes)('is emptied when the admin %s', async (_name, change) => {
    queryClient.setQueryData(['users'], 'seen by admin_1')
    await change()
    expect(useSessionStore.getState().user?.id).not.toBe('admin_1')
    expect(queryClient.getQueryCache().getAll()).toEqual([])
  })

  it.each(changes)('is not refilled by a query in flight when the admin %s', async (_name, change) => {
    const { wait, release } = gate()
    let answered = false
    server.use(
      http.get('*/api/v1/admin/audit', async () => {
        await wait
        answered = true
        return HttpResponse.json('seen by admin_1')
      }),
    )
    const { unmount } = renderHook(
      () => useQuery({ queryKey: ['audit'], queryFn: () => apiGet('/api/v1/admin/audit') }),
      { wrapper },
    )
    await waitFor(() => expect(queryClient.isFetching()).toBe(1))
    await act(change)
    unmount()
    release()
    await waitFor(() => expect(answered).toBe(true))
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(queryClient.getQueryCache().getAll()).toEqual([])
  })

  it.each([
    ['stays empty', undefined],
    ['keeps what the next admin loaded', { user: { id: 'u1', role: 'user' } }],
  ])('%s when a change by the previous admin fails late', async (_name, loaded) => {
    const { wait, release } = gate()
    server.use(
      http.patch('*/api/v1/admin/users/u1', async () => {
        await wait
        return HttpResponse.json({ error: 'No' }, { status: 400 })
      }),
    )
    queryClient.setQueryData(userKeys.detail('u1'), { user: { id: 'u1', role: 'ops' } })
    const { result } = renderHook(() => usePatchUser(), { wrapper })
    const patch = result.current
      .mutateAsync({ userId: 'u1', body: { role: 'support' } })
      .catch(() => 'failed')
    await waitFor(() =>
      expect(queryClient.getQueryData(userKeys.detail('u1'))).toMatchObject({
        user: { role: 'support' },
      }),
    )
    act(() => useSessionStore.getState().logout())
    if (loaded) queryClient.setQueryData(userKeys.detail('u1'), loaded)
    release()

    expect(await patch).toBe('failed')
    expect(queryClient.getQueryData(userKeys.detail('u1'))).toEqual(loaded)
  })

  it('still rolls a failed change back for the same admin', async () => {
    server.use(
      http.patch('*/api/v1/admin/users/u1', () =>
        HttpResponse.json({ error: 'No' }, { status: 400 }),
      ),
    )
    const before = { user: { id: 'u1', role: 'ops' } }
    queryClient.setQueryData(userKeys.detail('u1'), before)
    const { result } = renderHook(() => usePatchUser(), { wrapper })
    await act(() =>
      result.current.mutateAsync({ userId: 'u1', body: { role: 'support' } }).catch(() => null),
    )
    expect(queryClient.getQueryData(userKeys.detail('u1'))).toEqual(before)
  })

  it('is kept when the same admin is checked again', async () => {
    queryClient.setQueryData(['users'], 'seen by admin_1')
    useSessionStore.setState({ status: 'loading' })
    await useSessionStore.getState().bootstrap()
    expect(queryClient.getQueryData(['users'])).toBe('seen by admin_1')
  })
})
