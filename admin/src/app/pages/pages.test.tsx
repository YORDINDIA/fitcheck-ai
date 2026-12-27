import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { ForbiddenPage } from '@/app/pages/ForbiddenPage'
import { NotFoundPage } from '@/app/pages/NotFoundPage'
import { renderWithProviders } from '@/test/utils'

describe('error pages', () => {
  it.each([
    ['404', NotFoundPage, 'Page not found'],
    ['403', ForbiddenPage, 'No access'],
  ])('the %s page has its title as the page heading', (_name, Page, title) => {
    renderWithProviders(<Page />)
    expect(screen.getByRole('heading', { level: 1, name: title })).toBeInTheDocument()
  })
})
