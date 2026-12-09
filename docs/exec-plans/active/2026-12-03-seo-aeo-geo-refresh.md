# Plan: SEO, AEO, and GEO refresh

Status: active
Started: 2026-12-03
Owner: agent

## Goal

Improve technical search health, answer-engine extraction, generative-engine
citation readiness, and measurable organic signup attribution without adding
unsupported claims or thin pages.

## Non-goals

- No fabricated statistics, reviews, ratings, or freshness dates.
- No paid links, doorway pages, or external account submissions from this repo.
- No new backend API or authentication flow.

## Acceptance criteria

- [x] Build-time route metadata has one authoritative registry and validates `lastmod` values for dated content.
- [x] Sitemap generation preserves existing blog URLs when the blog API is unavailable.
- [x] Non-home prerendered pages do not carry homepage-only JSON-LD.
- [x] Unknown crawler marketing paths return 404 and `noindex`.
- [x] Blog search and invalid categories are `noindex`.
- [x] Intent and city pages emit route-matching answer-engine schema.
- [x] Organic signup attribution survives registration and OAuth redirects.
- [x] `npm run lint`, `npm test -- --run`, and `npm run build` pass.

## Context / links

- Existing baseline: `docs/exec-plans/active/2026-08-01-seo-geo-aeo.md`
- Measurement playbook: `docs/geo/measurement-and-monitoring.md`
- Data study blueprint: `docs/geo/data-study-blueprint.md`

## Progress log

| Date | Note |
|------|------|
| 2026-12-03 | Started implementation after repository audit. |
| 2026-12-03 | Completed technical SEO, schema, crawl, freshness, attribution, and build verification. |

## Decision log

| Date | Decision | Why |
|------|----------|-----|
| 2026-12-03 | Keep `scripts/seo-content.mjs` as the build-time registry. | Sitemap, prerender, and LLM artifacts already consume it. |
| 2026-12-03 | Use the current date only for content that is actually reviewed. | Avoid false freshness signals. |
| 2026-12-03 | Leave static content dates unchanged until the page copy or sources are reviewed. | Prevent misleading freshness signals. |

## Verification

```bash
cd frontend && npm run lint && npm test -- --run && npm run build
```

## Deferred debt

- External Search Console, Bing, entity profile, video, and data-study work still requires authenticated human action.
