import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { CalendarView } from '../CalendarView'

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it.each([
  ['31 January', new Date(2026, 0, 31, 12), 'Next', [2026, 1]],
  ['31 January in a leap year', new Date(2028, 0, 31, 12), 'Next', [2028, 1]],
  ['31 March', new Date(2026, 2, 31, 12), 'Previous', [2026, 1]],
  ['31 December', new Date(2026, 11, 31, 12), 'Next', [2027, 0]],
])('from %s, one click shows the adjacent month', (_name, today, button, expected) => {
  vi.setSystemTime(today)
  const onMonthChange = vi.fn()
  render(<CalendarView events={[]} outfits={[]} initialViewMode="month" onMonthChange={onMonthChange} />)
  fireEvent.click(screen.getByRole('button', { name: new RegExp(`^${button}`) }))
  const shown = onMonthChange.mock.lastCall![0] as Date
  expect([shown.getFullYear(), shown.getMonth()]).toEqual(expected)
})
