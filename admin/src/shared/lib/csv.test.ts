import * as fc from 'fast-check'
import { describe, expect, it } from 'vitest'

import { buildCsv } from './csv'

/** RFC 4180 reader: rows of unquoted cells, BOM dropped. */
function parseCsv(document: string): string[][] {
  const text = document.replace(/^\uFEFF/, '')
  const rows: string[][] = [[]]
  let cell = ''
  let quoted = false
  for (let i = 0; i < text.length; i += 1) {
    const char = text.charAt(i)
    if (quoted) {
      if (char !== '"') cell += char
      else if (text.charAt(i + 1) === '"') {
        cell += '"'
        i += 1
      } else quoted = false
    } else if (char === '"') quoted = true
    else if (char === ',') {
      rows.at(-1)?.push(cell)
      cell = ''
    } else if (char === '\r' && text.charAt(i + 1) === '\n') {
      rows.at(-1)?.push(cell)
      rows.push([])
      cell = ''
      i += 1
    } else cell += char
  }
  rows.at(-1)?.push(cell)
  return rows
}

/** Independent statement of the rule in backend admin_gift_service._safe_csv_cell. */
const FORMULA_START = /^(?:[ \t\r\n]*[=+\-@]|[\t\r\n])/

const cellText = fc.oneof(
  fc.string({ unit: 'binary' }),
  fc.string({ unit: fc.constantFrom('=', '+', '-', '@', '\t', '\r', '\n', ' ', '"', "'", ',', 'a', '1') }),
)

describe('buildCsv', () => {
  it.each([
    '=HYPERLINK("http://x","y")',
    '+1',
    '-1',
    '@SUM(A1)',
    '  =1+1',
    '\t=1',
    '\ttab',
    '\rcarriage',
    '\nnewline',
  ])('prefixes a value a spreadsheet would run as a formula: %j', (value) => {
    const [, row] = parseCsv(buildCsv([value], [{ label: 'Name', value: (v) => v }]))
    expect(row).toEqual([`'${value}`])
  })

  it('keeps numbers, booleans and empty values as they are', () => {
    const csv = buildCsv(
      [{ n: -5, b: false, e: null, u: undefined }],
      [
        { label: 'n', value: (row) => row.n },
        { label: 'b', value: (row) => row.b },
        { label: 'e', value: (row) => row.e },
        { label: 'u', value: (row) => row.u },
      ],
    )
    expect(csv).toBe('\uFEFFn,b,e,u\r\n-5,false,,')
  })

  it('never exports a formula and always round-trips', async () => {
    await fc.assert(
      fc.property(
        fc.array(fc.tuple(cellText, cellText), { minLength: 1, maxLength: 5 }),
        cellText,
        (rows, label) => {
          const parsed = parseCsv(
            buildCsv(rows, [
              { label, value: (row) => row[0] },
              { label: 'b', value: (row) => row[1] },
            ]),
          )
          for (const cell of parsed.flat()) expect(cell).not.toMatch(FORMULA_START)
          const restore = (cell: string, original: string) =>
            FORMULA_START.test(original) ? cell.slice(1) : cell
          expect(parsed.map((row) => row.length)).toEqual([2, ...rows.map(() => 2)])
          expect(restore(parsed[0]?.[0] ?? '', label)).toBe(label)
          rows.forEach((row, index) => {
            expect(parsed[index + 1]?.map((cell, i) => restore(cell, row[i] ?? ''))).toEqual(row)
          })
        },
      ),
    )
  })
})
