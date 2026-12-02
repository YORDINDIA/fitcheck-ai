import { describe, expect, it } from 'vitest'

import { buildArticleSchema, buildCollectionPageSchema, buildWebPageSchema } from '@/components/seo/JsonLd'

describe('SEO structured data', () => {
  it('omits invalid dates and uses an organization author fallback', () => {
    const schema = buildArticleSchema({
      headline: 'Wardrobe guide',
      authorName: '',
      datePublished: 'not-a-date',
      dateModified: 'also-not-a-date',
      url: 'https://fitcheckaiapp.com/blog/wardrobe-guide',
    })

    expect(schema.author).toEqual({ '@type': 'Organization', name: 'FitCheck AI' })
    expect(schema).not.toHaveProperty('datePublished')
    expect(schema).not.toHaveProperty('dateModified')
  })

  it('describes answer pages and blog collections with their canonical URLs', () => {
    const page = buildWebPageSchema({
      name: 'What to wear today',
      url: 'https://fitcheckaiapp.com/guides/what-to-wear-today',
      description: 'A weather-aware outfit guide.',
      dateModified: '2026-12-03',
      speakableSelectors: ['#seo-page-lede'],
    })
    const collection = buildCollectionPageSchema({
      name: 'Style blog',
      url: 'https://fitcheckaiapp.com/blog',
      description: 'Style and wardrobe guides.',
      items: [{ name: 'Wardrobe guide', url: 'https://fitcheckaiapp.com/blog/wardrobe-guide' }],
    })

    expect(page).toMatchObject({
      '@type': 'WebPage',
      url: 'https://fitcheckaiapp.com/guides/what-to-wear-today',
      speakable: { cssSelector: ['#seo-page-lede'] },
    })
    expect(collection.mainEntity.itemListElement).toEqual([
      {
        '@type': 'ListItem',
        position: 1,
        name: 'Wardrobe guide',
        url: 'https://fitcheckaiapp.com/blog/wardrobe-guide',
      },
    ])
  })
})
