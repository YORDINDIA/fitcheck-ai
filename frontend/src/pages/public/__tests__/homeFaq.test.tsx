/** The home page shows few questions; what it tells search engines must be what it shows. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { HelmetProvider } from 'react-helmet-async'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/api/waitlist', () => ({ joinWaitlist: vi.fn() }))

import FAQPage from '../FAQPage'
import LandingPage from '../LandingPage'

const open = async (page: JSX.Element) => {
  const { container } = render(<HelmetProvider><MemoryRouter>{page}</MemoryRouter></HelmetProvider>)
  const schema = await waitFor(() => {
    const found = [...document.querySelectorAll('script[type="application/ld+json"]')]
      .flatMap((script) => {
        const json = JSON.parse(script.textContent ?? '{}')
        return Array.isArray(json) ? json : json['@graph'] ?? [json]
      })
      .find((node) => node['@type'] === 'FAQPage')
    expect(found).toBeDefined()
    return found as { mainEntity: { name: string; acceptedAnswer: { text: string } }[] }
  })
  return {
    schema: schema.mainEntity.map((entry) => [entry.name, entry.acceptedAnswer.text]),
    visible: [...container.querySelectorAll('.cp-faq-item')].map((item) => [
      item.querySelector('.cp-faq-q')?.textContent,
      item.querySelector('.cp-faq-body p')?.textContent,
    ]),
  }
}

afterEach(() => {
  cleanup()
  document.head.innerHTML = ''
})

describe('questions', () => {
  it.each([
    ['home', <LandingPage key="home" />, 5],
    ['/faq', <FAQPage key="faq" />, 24],
  ])('%s declares exactly the questions and answers it shows', async (_name, page, count) => {
    const { schema, visible } = await open(page)
    expect(visible).toHaveLength(count)
    expect(schema).toEqual(visible)
  })

  it('home links to the rest, and /faq has the questions that moved with their links', async () => {
    await open(<LandingPage />)
    expect(screen.getByRole('link', { name: /Open the full FAQ/ })).toHaveAttribute('href', '/faq')
    cleanup()
    document.head.innerHTML = ''

    const { visible } = await open(<FAQPage />)
    expect(visible.map(([question]) => question)).toEqual(
      expect.arrayContaining(['What is a virtual closet app?', 'Who is FitCheck for?', 'Does virtual try-on use my real clothes?']),
    )
    for (const path of ['/compare/fitcheck-vs-whering', '/best/virtual-closet-apps', '/for/content-creators']) {
      expect(document.querySelector(`a[href="${path}"]`), path).not.toBeNull()
    }
  })

  it('keeps the folded plan comparison in the page', async () => {
    await open(<LandingPage />)
    const table = screen.getByText('FitCheck plan and usage limit comparison').closest('details')
    expect(table).not.toBeNull()
    expect(table).not.toHaveAttribute('open')
  })
})
