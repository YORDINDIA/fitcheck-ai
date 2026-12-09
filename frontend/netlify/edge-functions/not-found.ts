/**
 * Crawler soft-404 guard.
 *
 * The SPA fallback (`/* → /app-shell.html`, 200) makes every unknown URL look
 * indexable. For search/AI crawlers, paths outside the known public surface
 * get a real 404 with `X-Robots-Tag: noindex` so Google, Bing and AI engines
 * don't index garbage URLs. Real users still get the SPA fallback.
 *
 * Runs after og-tags (shared outfits) and seo-html (blog) in netlify.toml;
 * those functions return a Response for the paths they own, ending the chain.
 */
import type { Context } from '@netlify/edge-functions'
import { isCrawler } from '../lib/crawler-user-agents.ts'
import { PUBLIC_SEO_PATHS } from '../lib/public-routes.ts'

// Exact public paths (see scripts/seo-content.mjs — keep in sync)
// Prefixes that are valid public or app surfaces (app routes are robots-disallowed)
const KNOWN_PREFIXES = [
  '/dashboard',
  '/wardrobe',
  '/outfits',
  '/calendar',
  '/recommendations',
  '/try-on',
  '/photoshoot',
  '/profile',
  '/settings',
  '/auth/',
  '/admin/',
  '/api/',
  '/.well-known/',
  '/.netlify/',
  '/assets/',
]

// Gift claim pages are public. og-tags.ts serves them with OG tags and calls
// next() for them, so they must pass here too. Same shape as og-tags' match.
const GIFT_PATH = /^\/gift\/[a-f0-9-]+$/i

function hasFileExtension(pathname: string): boolean {
  return /\.[a-z0-9]{1,8}$/i.test(pathname) && !pathname.endsWith('/')
}

function isKnownPath(pathname: string): boolean {
  const clean = pathname.replace(/\/+$/, '') || '/'
  if (PUBLIC_SEO_PATHS.has(clean) || PUBLIC_SEO_PATHS.has(pathname)) return true
  if (/^\/blog\/[a-z0-9-]+$/i.test(clean)) return true
  if (/^\/blog\/category\/[a-z0-9-]+$/i.test(clean)) return true
  if (/^\/shared\/outfits\/[a-f0-9-]+$/i.test(clean)) return true
  if (KNOWN_PREFIXES.some((prefix) => pathname.startsWith(prefix))) return true
  if (GIFT_PATH.test(pathname)) return true
  if (pathname === '/index.html' || pathname === '/') return true
  return false
}

export default async function handler(
  request: Request,
  context: Context
): Promise<Response> {
  const url = new URL(request.url)
  const userAgent = request.headers.get('user-agent')

  if (!isCrawler(userAgent)) {
    return context.next()
  }

  if (hasFileExtension(url.pathname) || isKnownPath(url.pathname)) {
    return context.next()
  }

  return new Response(
    '<!doctype html><html><head><meta name="robots" content="noindex, nofollow"><title>404 — Not found</title></head><body><h1>404</h1><p>Page not found.</p></body></html>',
    {
      status: 404,
      headers: {
        'content-type': 'text/html; charset=utf-8',
        'x-robots-tag': 'noindex, nofollow',
      },
    }
  )
}

export const config = {
  path: '/*',
}
