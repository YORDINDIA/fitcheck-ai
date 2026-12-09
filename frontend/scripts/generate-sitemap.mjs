/**
 * Build-time sitemap generator.
 * Writes public/sitemap.xml (and dist/sitemap.xml when dist exists).
 * Optionally merges published blog posts from the API.
 */
import {
  existsSync,
  mkdirSync,
  readFileSync,
  writeFileSync,
} from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { SITE, SEO_ROUTES, urlForPath } from './seo-content.mjs'

const __dirname = dirname(fileURLToPath(import.meta.url))
const root = join(__dirname, '..')
const publicSitemap = join(root, 'public', 'sitemap.xml')

function escapeXml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function validLastmod(value) {
  if (!value) return undefined
  const date = String(value).slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return undefined
  const parsed = new Date(`${date}T00:00:00Z`)
  if (Number.isNaN(parsed.getTime())) return undefined
  return parsed.toISOString().slice(0, 10) === date ? date : undefined
}

function urlEntry({ loc, lastmod, changefreq, priority, image }) {
  let xml = `  <url>\n    <loc>${escapeXml(loc)}</loc>`
  const normalizedLastmod = validLastmod(lastmod)
  if (normalizedLastmod) {
    xml += `\n    <lastmod>${normalizedLastmod}</lastmod>`
  }
  xml += `\n    <changefreq>${changefreq}</changefreq>\n    <priority>${priority}</priority>`
  if (image) {
    xml += `\n    <image:image>\n      <image:loc>${escapeXml(image.loc)}</image:loc>\n      <image:title>${escapeXml(image.title)}</image:title>\n    </image:image>`
  }
  return `${xml}\n  </url>`
}

function normalizeBlogPost(post) {
  if (!post?.slug) return null
  return {
    slug: String(post.slug),
    lastmod: validLastmod(post.updated_at || post.date),
  }
}

/**
 * Fetch published blog slugs. `ok: false` lets the caller preserve the last
 * good sitemap instead of replacing it with a static-only file during an API
 * outage.
 */
export async function fetchBlogSlugs(fetchImpl = globalThis.fetch) {
  const base =
    process.env.SITEMAP_API_URL ||
    process.env.VITE_API_URL ||
    process.env.VITE_API_BASE_URL ||
    'https://api.fitcheckaiapp.com'

  const posts = []
  try {
    let page = 1
    let totalPages = 1
    while (page <= totalPages && page <= 20) {
      const res = await fetchImpl(
        `${base.replace(/\/$/, '')}/api/v1/blog/posts?page=${page}&page_size=50`,
        { headers: { Accept: 'application/json' } }
      )
      if (!res.ok) return { ok: false, posts: [] }

      const json = await res.json()
      const data = json.data || json
      const list = data.posts || data.items
      if (!Array.isArray(list)) return { ok: false, posts: [] }

      for (const post of list) {
        const normalized = normalizeBlogPost(post)
        if (normalized) posts.push(normalized)
      }
      totalPages = data.total_pages || data.totalPages || 1
      page += 1
    }
  } catch (error) {
    console.warn('[sitemap] Blog fetch skipped:', error.message)
    return { ok: false, posts: [] }
  }

  const unique = new Map(posts.map((post) => [post.slug, post]))
  return { ok: true, posts: [...unique.values()] }
}

/** Read blog entries from the last successful sitemap for API outage fallback. */
export function readExistingBlogPosts(file = publicSitemap) {
  if (!existsSync(file)) return []
  const xml = readFileSync(file, 'utf8')
  const entries = xml.match(/<url>[\s\S]*?<\/url>/g) || []
  const posts = []
  for (const entry of entries) {
    const loc = entry.match(/<loc>([^<]+)<\/loc>/)?.[1]
    const prefix = `${SITE}/blog/`
    if (!loc?.startsWith(prefix)) continue
    const slug = loc.slice(prefix.length)
    if (!slug || slug.includes('/')) continue
    posts.push({
      slug,
      lastmod: validLastmod(entry.match(/<lastmod>([^<]+)<\/lastmod>/)?.[1]),
    })
  }
  return posts
}

export function buildSitemapXml(blogPosts) {
  const entries = [
    urlEntry({
      loc: `${SITE}/`,
      changefreq: 'weekly',
      priority: '1.0',
      image: {
        loc: `${SITE}/og-default.jpg`,
        title: 'FitCheck AI - AI Virtual Closet & Outfit Planner',
      },
    }),
    ...SEO_ROUTES.filter((route) => route.path !== '/').map((route) =>
      urlEntry({
        loc: urlForPath(route.path),
        lastmod: route.lastmod,
        changefreq: route.changefreq,
        priority: route.priority,
      })
    ),
    ...blogPosts.map((post) =>
      urlEntry({
        loc: `${SITE}/blog/${post.slug}`,
        lastmod: post.lastmod,
        changefreq: 'monthly',
        priority: '0.7',
      })
    ),
  ]

  return `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
        xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">
${entries.join('\n')}
</urlset>
`
}

async function main() {
  const result = await fetchBlogSlugs()
  const blogPosts = result.ok ? result.posts : readExistingBlogPosts()
  if (!result.ok) {
    console.warn(
      `[sitemap] Blog API unavailable; preserving ${blogPosts.length} blog URL(s) from the existing sitemap`
    )
  }

  const xml = buildSitemapXml(blogPosts)
  const targets = [publicSitemap]
  if (existsSync(join(root, 'dist'))) targets.push(join(root, 'dist', 'sitemap.xml'))

  for (const file of targets) {
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, xml, 'utf8')
    console.log(`[sitemap] Wrote ${file} (${SEO_ROUTES.length + blogPosts.length} URLs, ${blogPosts.length} blog)`)
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  main().catch((error) => {
    console.error(error)
    process.exit(1)
  })
}
