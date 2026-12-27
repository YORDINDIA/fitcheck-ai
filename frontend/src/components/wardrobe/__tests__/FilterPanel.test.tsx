import { useState } from 'react'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import { FilterPanel, type ItemFilters } from '../FilterPanel'

const none: ItemFilters = { search: '', category: 'all', color: '', occasion: '', condition: 'all', isFavorite: false }

let current: ItemFilters
function Harness({ initial = {} }: { initial?: Partial<ItemFilters> }) {
  const [filters, setFilters] = useState({ ...none, ...initial })
  current = filters
  return (
    <FilterPanel
      filters={filters}
      sort={{ sortBy: 'date_added', sortOrder: 'desc', isGridView: true }}
      onFilterChange={(key, value) => setFilters((f) => ({ ...f, [key]: value }))}
      onSortChange={vi.fn()}
      onResetFilters={() => setFilters(none)}
    />
  )
}
const choose = async (select: string, option: string) => {
  await userEvent.click(screen.getByRole('combobox', { name: select }))
  await userEvent.click(await screen.findByRole('option', { name: option }))
}

beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false
  Element.prototype.scrollIntoView = () => {}
})

describe('FilterPanel', () => {
  it('leaves the category to the chips', async () => {
    render(<Harness initial={{ category: 'tops', search: 'linen' }} />)
    expect(screen.getAllByRole('combobox').map((c) => c.getAttribute('aria-label'))).toEqual([
      'Color', 'Condition', 'Use Case', 'Sort By',
    ])
    // Nothing to repeat: the active chip and the search field already show both.
    expect(screen.queryByText('Active:')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Filters and sort' }))
    expect(within(screen.getByRole('dialog')).queryByText('All Categories')).toBeNull()
  })

  it('filters by a listed use case and back to all', async () => {
    render(<Harness />)
    await choose('Use Case', 'Party')
    expect(current.occasion).toBe('party')
    await choose('Use Case', 'All Use Cases')
    expect(current.occasion).toBe('')
  })

  it('takes a custom use case from the keyboard and lists it', async () => {
    render(<Harness />)
    await choose('Use Case', 'Custom use case…')
    expect(screen.getByRole('combobox', { name: 'Use Case' })).toHaveTextContent('Custom use case…')
    const input = screen.getByRole('textbox', { name: 'Custom use case' })
    expect(input).toHaveFocus()
    await userEvent.type(input, 'Garden Wedding{Enter}')
    expect(current.occasion).toBe('garden wedding')
    expect(screen.queryByRole('textbox', { name: 'Custom use case' })).toBeNull()
    expect(screen.getByRole('combobox', { name: 'Use Case' })).toHaveFocus()
    expect(screen.getByRole('combobox', { name: 'Use Case' })).toHaveTextContent(/garden wedding/i)
  })

  it('names each select while it filters nothing, and shows the value once it does', async () => {
    render(<Harness />)
    const select = (name: string) => screen.getByRole('combobox', { name })
    // "All conditions" and "All use cases" are cut to the same words in some languages.
    expect(['Color', 'Condition', 'Use Case'].map((name) => select(name).textContent)).toEqual([
      'Color', 'Condition', 'Use Case',
    ])
    await choose('Color', 'Navy')
    await choose('Condition', 'Dirty')
    await choose('Use Case', 'Party')
    expect(['Color', 'Condition', 'Use Case'].map((name) => select(name).textContent)).toEqual([
      'Navy', 'Dirty', 'Party',
    ])
  })

  it.each([
    ['Escape', () => userEvent.keyboard('gym{Escape}')],
    ['Cancel', () => userEvent.click(screen.getByRole('button', { name: 'Cancel' }))],
    ['Enter in the empty field', () => userEvent.keyboard('{Enter}')],
  ])('closes the custom use case field with %s and keeps the filter', async (_how, dismiss) => {
    render(<Harness initial={{ occasion: 'party' }} />)
    await choose('Use Case', 'Custom use case…')
    await dismiss()
    expect(screen.queryByRole('textbox', { name: 'Custom use case' })).toBeNull()
    expect(current.occasion).toBe('party')
    const select = screen.getByRole('combobox', { name: 'Use Case' })
    expect(select).toHaveFocus()
    expect(select).toHaveTextContent('Party')
    await choose('Use Case', 'Custom use case…')
    expect(screen.getByRole('textbox', { name: 'Custom use case' })).toHaveValue('')
  })
})
