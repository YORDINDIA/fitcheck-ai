import { expect, it } from 'vitest'
import { addMonths } from '../utils'

it('every date from 2024 to 2032: one month back or forward lands in that month, on the same or its last day', () => {
  let checked = 0
  for (const day = new Date(2024, 0, 1, 14, 30); day.getFullYear() <= 2032; day.setDate(day.getDate() + 1)) {
    for (const step of [-1, 1]) {
      const moved = addMonths(day, step)
      const monthIndex = (d: Date) => d.getFullYear() * 12 + d.getMonth()
      const daysInMonth = new Date(moved.getFullYear(), moved.getMonth() + 1, 0).getDate()
      if (
        monthIndex(moved) !== monthIndex(day) + step ||
        moved.getDate() !== Math.min(day.getDate(), daysInMonth) ||
        moved.getHours() !== 14
      ) {
        expect.fail(`${day.toDateString()} ${step > 0 ? '+' : '-'} 1 month gave ${moved.toDateString()}`)
      }
      checked += 1
    }
  }
  expect(checked).toBe(3288 * 2)
})
