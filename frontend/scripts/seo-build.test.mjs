import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'

import {
  buildSitemapXml,
  fetchBlogSlugs,
  readExistingBlogPosts,
} from './generate-sitemap.mjs'
import { blogMarkdown, extractBlogMirrors, fetchBlogPosts } from './generate-llms.mjs'
import { SEO_ROUTES } from './seo-content.mjs'

test('preserves blog URLs from the previous sitemap', () => {
  const dir = mkdtempSync(join(tmpdir(), 'fitcheck-seo-'))
  const file = join(dir, 'sitemap.xml')
  writeFileSync(
    file,
    `<urlset><url><loc>https://fitcheckaiapp.com/blog/wardrobe-guide</loc><lastmod>2026-08-01</lastmod></url></urlset>`,
  )

  try {
    assert.deepEqual(readExistingBlogPosts(file), [
      { slug: 'wardrobe-guide', lastmod: '2026-08-01' },
    ])
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

test('reports an API failure so the caller can use the sitemap fallback', async () => {
  const result = await fetchBlogSlugs(async () => ({ ok: false }))
  assert.deepEqual(result, { ok: false, posts: [] })
})

test('normalizes blog metadata for LLM mirrors', async () => {
  const posts = await fetchBlogPosts(async () => ({
    ok: true,
    json: async () => ({
      posts: [
        {
          slug: 'wardrobe-guide',
          title: 'Wardrobe Guide',
          excerpt: 'A practical guide.',
          category: 'Wardrobe',
          date: '2026-12-01T00:00:00Z',
          keywords: ['closet', 'outfits'],
        },
      ],
      total_pages: 1,
    }),
  }))

  assert.equal(posts.ok, true)
  assert.equal(posts.posts.length, 1)
  assert.match(blogMarkdown(posts.posts[0]), /Canonical: https:\/\/fitcheckaiapp\.com\/blog\/wardrobe-guide/)
  assert.match(blogMarkdown(posts.posts[0]), /Keywords: closet, outfits/)
})

test('recovers per-blog mirrors from the previous LLM corpus', () => {
  const corpus = [
    '# Blog posts',
    '',
    '# Wardrobe Guide',
    '',
    '> A practical guide.',
    '',
    'Canonical: https://fitcheckaiapp.com/blog/wardrobe-guide',
    '',
    'Category: Wardrobe',
  ].join('\n')

  assert.deepEqual(extractBlogMirrors(corpus), [
    {
      slug: 'wardrobe-guide',
      markdown: '# Wardrobe Guide\n\n> A practical guide.\n\nCanonical: https://fitcheckaiapp.com/blog/wardrobe-guide\n\nCategory: Wardrobe\n',
    },
  ])
})

test('emits verified lastmod values for blog routes', () => {
  const xml = buildSitemapXml([
    { slug: 'wardrobe-guide', lastmod: '2026-08-01' },
    { slug: 'bad-date', lastmod: 'not-a-date' },
  ])

  assert.match(xml, /<loc>https:\/\/fitcheckaiapp\.com\/blog\/wardrobe-guide<\/loc>[\s\S]*<lastmod>2026-08-01<\/lastmod>/)
  assert.doesNotMatch(xml, /<loc>https:\/\/fitcheckaiapp\.com\/blog\/bad-date<\/loc>[\s\S]*<lastmod>/)
  assert.doesNotMatch(xml, /<lastmod>2026-99-99<\/lastmod>/)
})

test('keeps the edge SEO manifest aligned with build routes', () => {
  const edgeSource = readFileSync(
    join(import.meta.dirname, '../netlify/lib/public-routes.ts'),
    'utf8',
  )
  const edgePaths = new Set(
    [...edgeSource.matchAll(/^\s*'([^']+)',?$/gm)].map((match) => match[1]),
  )
  const buildPaths = SEO_ROUTES.map((route) => route.path)

  assert.deepEqual([...edgePaths].sort(), [...buildPaths].sort())

  const runtimeSource = readFileSync(
    join(import.meta.dirname, '../src/routes/publicRoutes.ts'),
    'utf8',
  )
  const runtimePaths = new Set([
    ...[...runtimeSource.matchAll(/path:\s*'([^']+)'/g)].map((match) => match[1]),
    ...[...runtimeSource.matchAll(/^\s*'([^']+)',?$/gm)].map((match) => match[1]),
  ])
  assert.ok(
    buildPaths.every(
      (path) => runtimePaths.has(path) || (path.startsWith('/wear/') && runtimePaths.has('/wear/:citySlug')),
    ),
  )
})

test('one shared robots policy lets crawlers discover public pages without inviting private app crawling', () => {
  const robots = readFileSync(new URL('../public/robots.txt', import.meta.url), 'utf8')
  const values = (key) => [...robots.matchAll(new RegExp('^' + key + ': +([^#\\r\\n]+)', 'gmi'))].map((m) => m[1].trim())
  // A more specific User-agent group would replace (not inherit) the wildcard rules.
  assert.deepEqual(values('User-agent'), ['*'])
  assert.deepEqual(values('Sitemap'), ['https://fitcheckaiapp.com/sitemap.xml'])
  assert.ok(values('Allow').includes('/shared/outfits/'))
  assert.ok(values('Allow').includes('/'))
  for (const path of ['/dashboard', '/wardrobe', '/outfits', '/calendar', '/recommendations',
    '/try-on', '/gamification', '/profile', '/settings', '/photoshoot', '/auth/', '/admin/',
    '/api/', '/welcome$', '/gifts$']) {
    assert.ok(values('Disallow').includes(path), path)
  }
})

test('edge modules use resolvable, explicit file names for relative imports', async () => {
  const { readdirSync, statSync } = await import('node:fs')
  const dir = new URL('../netlify/edge-functions/', import.meta.url)
  for (const name of readdirSync(dir).filter(n => n.endsWith('.ts'))) {
    const file = new URL(name, dir)
    for (const [, specifier] of readFileSync(file, 'utf8').matchAll(/\bfrom\s+['"](\.{1,2}\/[^'"]+)['"]/g)) {
      assert.ok(statSync(new URL(specifier, file), { throwIfNoEntry: false })?.isFile(), name + ': ' + specifier)
    }
  }
})

test('non-production IndexNow builds stop before key handling and submission', async () => {
  const { execFileSync } = await import('node:child_process')
  for (const [NETLIFY, CONTEXT] of [['true', 'deploy-preview'], ['true', 'branch-deploy'], ['', 'production']]) {
    const output = execFileSync(process.execPath, [
      '--input-type=module', '-e',
      'globalThis.fetch = () => { throw new Error("network forbidden"); }; await import("./scripts/ping-indexnow.mjs")',
    ], { cwd: new URL('../', import.meta.url), env: { ...process.env, NETLIFY, CONTEXT }, encoding: 'utf8' })
    assert.match(output, /Not a Netlify production build/)
  }
})

test('every Netlify edge entry point declares a handler, not a helper module', async () => {
  const { readdirSync } = await import('node:fs')
  const dir = new URL('../netlify/edge-functions/', import.meta.url)
  const entries = readdirSync(dir).filter(name => /\.(?:[cm]?[jt]s|[jt]sx)$/.test(name))
  assert.ok(entries.length > 0)
  for (const name of entries) {
    const src = readFileSync(new URL(name, dir), 'utf8')
    // The repository's handlers use this explicit form; data-only modules belong in netlify/lib.
    assert.match(src, /^export default (?:async )?function\b/m, name + ' must export a handler')
  }
})
