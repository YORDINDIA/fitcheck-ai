import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { SocialImportQueueReview } from '../SocialImportQueueReview'
import type { SocialImportPhoto } from '@/types'

const photo = {
  id: 'p1', ordinal: 1, source_photo_url: 'p.jpg',
  items: [{
    id: 'i1', name: 'Shirt', category: 'tops', colors: ['blue', 'white'], material: null,
    generation_error: 'No image',
  }],
} as unknown as SocialImportPhoto

const onApprove = vi.fn()
const onReject = vi.fn()
const onItemUpdate = vi.fn()
const field = (value: string) => screen.getByDisplayValue(value)
const press = (name: RegExp) => fireEvent.click(screen.getByRole('button', { name }))
const type = (input: HTMLElement, value: string) => {
  fireEvent.change(input, { target: { value } })
  fireEvent.blur(input)
}

const review = (awaitingPhoto: SocialImportPhoto) => (
  <SocialImportQueueReview
    awaitingPhoto={awaitingPhoto}
    onApprove={onApprove}
    onReject={onReject}
    onItemUpdate={onItemUpdate}
  />
)
let show: (photo: SocialImportPhoto) => void

beforeEach(() => {
  vi.resetAllMocks()
  onItemUpdate.mockResolvedValue(undefined)
  const view = render(review(photo))
  show = (next) => view.rerender(review(next))
})

describe('SocialImportQueueReview', () => {
  it('sends nothing when a field is left as it was', () => {
    screen.getAllByRole('textbox').forEach((input) => fireEvent.blur(input))
    type(field('Shirt'), ' Shirt ')
    type(field('blue, white'), 'blue,white')
    type(field('tops'), '')
    expect(onItemUpdate).not.toHaveBeenCalled()
  })

  it('sends a changed field once, also when the item has no image', async () => {
    type(field('Shirt'), 'Linen shirt')
    fireEvent.blur(field('Linen shirt'))
    expect(onItemUpdate.mock.calls).toEqual([['p1', 'i1', { name: 'Linen shirt' }]])
    await act(async () => {})
    type(field('Linen shirt'), 'Shirt')
    expect(onItemUpdate).toHaveBeenLastCalledWith('p1', 'i1', { name: 'Shirt' })
  })

  it('Approve waits for the edits that are still being saved', async () => {
    const answers: Array<() => void> = []
    onItemUpdate.mockImplementation(() => new Promise<void>((resolve) => answers.push(resolve)))
    type(field('Shirt'), 'Linen shirt')
    type(field('blue, white'), 'red')
    press(/approve/i)
    press(/approve/i)
    await act(async () => answers[1]())
    expect(onApprove).not.toHaveBeenCalled()
    await act(async () => answers[0]())
    expect(onApprove).toHaveBeenCalledTimes(1)
  })

  it('does not approve over an edit that failed, and sends it again on the next blur', async () => {
    onItemUpdate.mockRejectedValueOnce(new Error('offline'))
    type(field('Shirt'), 'Linen shirt')
    press(/approve/i)
    await act(async () => {})
    expect(onApprove).not.toHaveBeenCalled()

    fireEvent.blur(field('Linen shirt'))
    press(/approve/i)
    await act(async () => {})
    expect(onItemUpdate).toHaveBeenCalledTimes(2)
    expect(onApprove).toHaveBeenCalledTimes(1)
  })

  it('sends an edit that failed before Approve again, and approves only once it is saved', async () => {
    onItemUpdate.mockRejectedValue(new Error('offline'))
    type(field('Shirt'), 'Linen shirt')
    await act(async () => {})

    press(/approve/i)
    await act(async () => {})
    press(/approve/i)
    await act(async () => {})
    expect(onItemUpdate).toHaveBeenCalledTimes(3)
    expect(onItemUpdate).toHaveBeenLastCalledWith('p1', 'i1', { name: 'Linen shirt' })
    expect(onApprove).not.toHaveBeenCalled()

    onItemUpdate.mockResolvedValue(undefined)
    press(/approve/i)
    await act(async () => {})
    expect(onItemUpdate).toHaveBeenCalledTimes(4)
    expect(onApprove).toHaveBeenCalledTimes(1)
  })

  it('saves two quick edits of one field in the order they were made', async () => {
    const answers: Array<() => void> = []
    onItemUpdate.mockImplementation(() => new Promise<void>((resolve) => answers.push(resolve)))
    type(field('Shirt'), 'A')
    type(field('A'), 'B')
    type(field('blue, white'), 'red')
    const sent = () => onItemUpdate.mock.calls.map(([, , update]) => update)
    expect(sent()).toEqual([{ name: 'A' }, { colors: ['red'] }])

    await act(async () => answers.forEach((answer) => answer()))
    expect(sent().slice(2)).toEqual([{ name: 'B' }])
    press(/approve/i)
    await act(async () => {})
    expect(onApprove).not.toHaveBeenCalled()
    await act(async () => answers[2]())
    expect(onApprove).toHaveBeenCalledTimes(1)
  })

  it('a failed edit neither holds up the newer one nor is sent again after it', async () => {
    onItemUpdate.mockRejectedValueOnce(new Error('offline'))
    type(field('Shirt'), 'A')
    type(field('A'), 'B')
    type(field('B'), 'A')
    press(/approve/i)
    await act(async () => {})
    expect(onItemUpdate.mock.calls.map(([, , update]) => update.name)).toEqual(['A', 'B', 'A'])
    expect(onApprove).toHaveBeenCalledTimes(1)
  })

  it('sends the old text too after a failure, as the server may hold either', async () => {
    onItemUpdate.mockRejectedValueOnce(new Error('offline'))
    type(field('Shirt'), 'Linen shirt')
    await act(async () => {})
    type(field('Linen shirt'), 'Shirt')
    expect(onItemUpdate).toHaveBeenLastCalledWith('p1', 'i1', { name: 'Shirt' })
  })

  it('an edit of an item that an earlier approval saved neither blocks Approve nor stays on screen', async () => {
    onItemUpdate.mockRejectedValue(new Error('This item can no longer be edited'))
    type(field('Shirt'), 'Linen shirt')
    await act(async () => press(/approve/i))
    expect(onApprove).not.toHaveBeenCalled()

    show({ ...photo, items: [{ ...photo.items[0], status: 'saved' }] })
    expect(field('Shirt')).toBeDisabled()
    onItemUpdate.mockClear()
    await act(async () => press(/approve/i))
    expect(onItemUpdate).not.toHaveBeenCalled()
    expect(onApprove).toHaveBeenCalledTimes(1)
  })

  it('leaves an edit that failed on an earlier photo behind', async () => {
    onItemUpdate.mockRejectedValue(new Error('offline'))
    type(field('Shirt'), 'Linen shirt')
    await act(async () => {})
    press(/reject/i)
    await act(async () => {})
    expect(onReject).toHaveBeenCalledTimes(1)

    show({ ...photo, id: 'p2', items: [{ ...photo.items[0], id: 'i2' }] })
    press(/approve/i)
    await act(async () => {})
    expect(onItemUpdate).toHaveBeenCalledTimes(1)
    expect(onApprove).toHaveBeenCalledTimes(1)
  })
})
