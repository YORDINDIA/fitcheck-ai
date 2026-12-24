/**
 * Post-build: writes LLM-facing artifacts from the shared route registry:
 *  - dist/llms.txt        (copy of the maintained public/llms.txt)
 *  - dist/llms-full.txt   (llms.txt + page summaries for context-window use)
 *  - dist/<path>.md       (markdown mirror per public page, per llms.txt spec)
 */
import { readFileSync, writeFileSync, mkdirSync, existsSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { SITE, SEO_ROUTES, urlForPath } from './seo-content.mjs'

const __dirname = dirname(fileURLToPath(import.meta.url))
const root = join(__dirname, '..')
const dist = join(root, 'dist')
const publicDir = join(root, 'public')

/** One line: a line break in a title or excerpt could pass for a heading or a Canonical line. */
function escapeMd(text) {
  return String(text).replace(/\s+/g, ' ').replace(/\|/g, '\\|').trim()
}

function routeMarkdown(route) {
  const lines = [
    `# ${escapeMd(route.title)}`,
    '',
    `> ${escapeMd(route.description)}`,
    '',
    `Canonical: ${urlForPath(route.path)}`,
    '',
  ]
  const points = route.keyPoints || []
  if (points.length) {
    lines.push('## Key points')
    for (const point of points) lines.push(`- ${escapeMd(point)}`)
    lines.push('')
  }
  return lines.join('\n')
}

export function blogMarkdown(post) {
  const lines = [
    `# ${escapeMd(post.title)}`,
    '',
    `> ${escapeMd(post.excerpt || post.title)}`,
    '',
    `Canonical: ${urlForPath(`/blog/${post.slug}`)}`,
    '',
  ]
  if (post.category) lines.push(`Category: ${escapeMd(post.category)}`)
  if (post.author) lines.push(`Author: ${escapeMd(post.author)}`)
  if (post.date) lines.push(`Published: ${escapeMd(post.date)}`)
  if (post.updated_at) lines.push(`Updated: ${escapeMd(post.updated_at)}`)
  if (post.keywords?.length) {
    lines.push('', `Keywords: ${escapeMd(post.keywords.join(', '))}`)
  }
  return `${lines.join('\n').trimEnd()}\n`
}

/**
 * The blog mirrors that buildFullLlms wrote into a corpus. A line that starts
 * with "# " is always a title, and only a post has a Canonical under /blog/.
 */
export function extractBlogMirrors(corpus) {
  return corpus.split(/\n(?=# )/).flatMap((section) => {
    const slug = section.match(/^Canonical: \S+\/blog\/([a-z0-9][a-z0-9-]*)$/im)?.[1]
    return slug ? [{ slug, markdown: `${section.trimEnd()}\n` }] : []
  })
}

export async function fetchBlogPosts(fetchImpl = globalThis.fetch) {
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
      const response = await fetchImpl(
        `${base.replace(/\/$/, '')}/api/v1/blog/posts?page=${page}&page_size=50`,
        { headers: { Accept: 'application/json' } }
      )
      if (!response.ok) return { ok: false, posts: [] }

      const json = await response.json()
      const data = json.data || json
      const list = data.posts || data.items
      if (!Array.isArray(list)) return { ok: false, posts: [] }

      for (const post of list) {
        if (!post?.slug || !/^[a-z0-9][a-z0-9-]*$/i.test(post.slug)) continue
        posts.push({
          slug: String(post.slug),
          title: String(post.title || post.slug),
          excerpt: String(post.excerpt || ''),
          category: post.category ? String(post.category) : '',
          author: post.author ? String(post.author) : '',
          date: post.date ? String(post.date).slice(0, 10) : '',
          updated_at: post.updated_at ? String(post.updated_at).slice(0, 10) : '',
          keywords: Array.isArray(post.keywords) ? post.keywords.map(String) : [],
        })
      }
      totalPages = data.total_pages || data.totalPages || 1
      page += 1
    }
  } catch (error) {
    console.warn('[llms] Blog fetch skipped:', error.message)
    return { ok: false, posts: [] }
  }

  return { ok: true, posts: [...new Map(posts.map((post) => [post.slug, post])).values()] }
}

export function buildFullLlms(base, blogPosts) {
  const sections = SEO_ROUTES.map(routeMarkdown)
  const blogSections = blogPosts.map(blogMarkdown)
  return [
    base.trimEnd(),
    '# Page summaries',
    sections.join('\n'),
    blogSections.length ? '# Blog posts' : '',
    blogSections.join('\n'),
  ]
    .filter(Boolean)
    .join('\n\n')
}

async function main() {
  mkdirSync(dist, { recursive: true })

  const basePath = join(publicDir, 'llms.txt')
  if (!existsSync(basePath)) {
    console.error('[llms] public/llms.txt missing — aborting')
    process.exit(1)
  }
  const base = readFileSync(basePath, 'utf8')

  // dist/llms.txt — plain copy so crawlers get the same file as public/
  writeFileSync(join(dist, 'llms.txt'), base, 'utf8')

  const result = await fetchBlogPosts()
  let blogPosts = result.posts
  const fallbackPath = join(publicDir, 'llms-full.txt')

  // Keep the last successful corpus when the blog API is unavailable. Vite
  // clears dist before this script runs, so the fallback lives in public/.
  let full = buildFullLlms(base, blogPosts)
  let blogMirrors = blogPosts.map((post) => ({
    slug: post.slug,
    markdown: blogMarkdown(post),
  }))
  if (result.ok) {
    writeFileSync(fallbackPath, full, 'utf8')
  } else if (existsSync(fallbackPath)) {
    full = readFileSync(fallbackPath, 'utf8')
    blogMirrors = extractBlogMirrors(full)
    blogPosts = blogMirrors
    console.warn('[llms] Blog API unavailable; preserving the previous full corpus and blog mirrors')
  }
  writeFileSync(join(dist, 'llms-full.txt'), full, 'utf8')

  // Per-page markdown mirrors
  let mdCount = 0
  for (const route of SEO_ROUTES) {
    const rel = route.path === '/' ? 'index.md' : `${route.path.replace(/^\//, '')}.md`
    const file = join(dist, rel)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, routeMarkdown(route), 'utf8')
    mdCount += 1
  }
  for (const post of blogMirrors) {
    const file = join(dist, 'blog', `${post.slug}.md`)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, post.markdown, 'utf8')
    mdCount += 1
  }

  console.log(
    `[llms] Wrote llms.txt, llms-full.txt and ${mdCount} .md mirrors (${SEO_ROUTES.length} routes, ${blogMirrors.length} blog)`
  )
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  main()
}
