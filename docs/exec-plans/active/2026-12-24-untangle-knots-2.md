# Plan: untangle the knots, round 2

Status: done on the branch, waiting for the owner to review and merge  
Started: 2026-12-24  
Owner: agent runs it, the owner decides the items under Owner decisions

## Goal

Remove the couplings that the November pass (`untangle-knots.md`) left behind. Most are one rule written in two or three places, with the fix applied to only one copy. Then fix the five worst hierarchy and density problems, delete proven-dead code, stop tracking generated Flutter localization code, and write down the implicit state machines and invariants.

## Non-goals

- No push, merge, or pull request.
- No new migrations, hosted database access, or live Stripe, store, or AI calls.
- No removed API routes, response fields, or status values. Installed mobile builds depend on them.
- `video.mp4`, `videos/`, `output/icon-concepts/`, `flutter/web`, and the Docker files stay (owner decision).

## Acceptance criteria

- [x] Each knot has one commit on `refactor/untangle-knots-2`, or a logged rollback.
- [x] Each bug has a test that failed before its fix.
- [x] Tests and build pass for every app a commit touches.
- [x] State machines, invariants, and the bug ledger are documented with their evidence.
- [x] A clean clone passes the full check set.

## Context / links

- Earlier passes: `untangle-knots.md`, `whole-project-audit.md`, `2026-11-20-explicit-state-machines.md`
- Rules: [ARCHITECTURE.md](../../../ARCHITECTURE.md)

## Knots

Line numbers are from `672769e`, before any change.

| # | Knot | Type | Where | How | Result |
|---|------|------|-------|-----|--------|
| 1 | Every live Stripe webhook crashes | leaky abstraction | `backend/app/api/v1/subscription.py:588`, `backend/app/api/v1/subscription.py:737`, `backend/app/services/gift_service.py:654` | Convert the verified event to plain data once, at the edge. Test with real signed payloads. | Untangled in `c2d1ddd`. Passed: 4,837 backend tests |
| 2 | All logins share one auth client | leaky abstraction | `backend/app/db/connection.py:116`, `backend/app/api/v1/auth.py:249`, `backend/app/api/v1/auth.py:466`, `backend/app/api/v1/auth.py:655` | Make a fresh, non-persisting auth client for each operation. | Untangled in `4835a1f`. Passed: 4,843 backend tests |
| 3 | Stripe and store billing rules drifted | drifted copy | `backend/app/services/subscription_service.py:561`, `backend/app/services/subscription_service.py:840`, `backend/app/services/subscription_service.py:709`, `backend/app/services/subscription_service.py:876`, `backend/app/services/subscription_service.py:1609` | One staleness rule and one current-subscription check for every provider. | Untangled in `c1a3789`. Passed: 5,048 backend tests |
| 4 | Webhook ledger copied; Apple ID misnamed | drifted copy | `backend/app/api/v1/iap.py:560`, `backend/app/services/iap_service.py:106`, `backend/app/api/v1/iap.py:33`, `backend/app/services/item_save_service.py:95`, `backend/app/services/outfit_service.py:70`, `backend/app/services/referral_service.py:25` | Read the real field, guard the finish step, keep one helper. | Untangled in `5207bf5` and `f2eec5a`. Passed: 5,063 backend tests |
| 5 | Batch and photoshoot job engines drifted | drifted copy | `backend/app/services/batch_job_service.py:980`, `backend/app/services/batch_job_service.py:416`, `backend/app/services/photoshoot_job_service.py:290`, `backend/app/services/photoshoot_job_service.py:628`, `backend/app/services/job_persistence.py:135`, `backend/app/api/v1/photoshoot.py:426` | Share the capacity and failure rules; ignore recovered shells. | Untangled in `f5cbcd5`. Passed: 5,166 backend tests |
| 6 | Social import holds one lock for the whole run | leaky abstraction | `backend/app/services/social_import_pipeline_service.py:268`, `backend/app/services/social_import_pipeline_service.py:1746`, `backend/app/services/social_import_job_store.py:389`, `backend/app/services/social_auth_service.py:271`, `backend/app/api/v1/social_import.py:483` | Signal cancel first, narrow the lock, always clean up credentials. | Untangled in `e74ea0b` and `1eec625`. Passed: 5,312 backend tests |
| 7 | Auth tokens live in two places | leaky abstraction | `frontend/src/api/client.ts:184`, `frontend/src/lib/auth.ts:64`, `frontend/src/stores/authStore.ts:239`, `frontend/src/pages/calendar/CalendarPage.tsx:34` | One owner for tokens; the other side reads it. | Untangled in `147f3fa`. Passed: 637 web tests |
| 8 | Request cache serves pre-change data | leaky abstraction | `frontend/src/lib/requestCache.ts:87`, `frontend/src/lib/requestCache.ts:158`, `frontend/src/stores/wardrobeStore.ts:60`, `frontend/src/stores/outfitStore.ts:56` | Drop in-flight entries, invalidate by prefix, delete debugSnapshot. | Untangled in `1aaf0b0`. Passed: 652 web tests |
| 9 | Closet filters leak into other pages | leaky abstraction | `frontend/src/pages/wardrobe/WardrobePage.tsx:249`, `frontend/src/pages/DashboardPage.tsx:176`, `frontend/src/pages/outfits/OutfitsPage.tsx:158`, `frontend/src/pages/recommendations/RecommendationsPage.tsx:209` | Filters belong to the closet page; other pages load unfiltered. | Untangled in `b62954e`. Passed: 662 web tests |
| 10 | Outfit generation written three times | drifted copy | `frontend/src/stores/outfitStore.ts:893`, `frontend/src/stores/outfitStore.ts:1152`, `frontend/src/stores/outfitStore.ts:1327`, `frontend/src/stores/photoshootStore.ts:305`, `frontend/src/hooks/useBatchSSE.ts:60` | One pipeline; reset run state on start. | Untangled in `0645dfc`. Passed: 686 web tests |
| 11 | Quota is counted three ways | drifted copy | `backend/app/services/ai_settings_service.py:207`, `backend/app/services/ai_settings_service.py:655`, `backend/app/services/ai_settings_service.py:688` | No blind retry, conditional reset, one limit function. | Untangled in `fb9a237`. Passed: 5,344 backend tests |
| 12 | Mobile batch and single upload drifted | drifted copy | `flutter/lib/features/wardrobe/providers/batch_extraction_provider.dart:717`, `flutter/lib/features/wardrobe/providers/batch_extraction_provider.dart:750`, `flutter/lib/features/wardrobe/providers/item_add_provider.dart:598`, `flutter/lib/core/services/sse_service.dart:142`, `backend/app/utils/sse_queue.py:1` | Share image choice and merge-by-ID; fix the parser. | Untangled in `4cd9ef8` and `d4aa273`. Passed: 658 mobile tests |
| 13 | Mobile dates bypass translations | drifted copy | `flutter/lib/core/utils/date_utils.dart:49`, `flutter/lib/core/i18n/locale_controller.dart:84`, `flutter/lib/core/i18n/locale_format.dart:1` | Pass the translations, send null, delete the extra helper. | Untangled in `3d736d6`. Passed: 609 mobile tests |
| 14 | Admin copies lost their safety checks | drifted copy | `admin/src/shared/lib/csv.ts:14`, `admin/src/shared/stores/sessionStore.ts:145`, `admin/src/features/audit/pages/AuditPage.tsx:83`, `admin/src/features/ops/api/ops.ts:28`, `admin/src/features/dashboard/api/dashboard.ts:60`, `admin/src/features/users/pages/UsersPage.tsx:71`, `backend/app/api/v1/admin/audit.py:25` | Match the backend rules; one owner per query key. | Untangled in `dd4c7b1` and `c0d558a`. Passed: 363 admin tests |
| 15 | Checks that run on only one path | drifted copy | `backend/app/api/v1/calendar.py:434`, `backend/app/mcp/executor.py:66`, `backend/app/core/security.py:182`, `backend/app/services/user_service.py:319`, `backend/app/services/gift_service.py:712` | Reuse the existing check on every path. | Untangled in `b811323`. Passed: 5,351 backend tests |
| 16 | Slow paths and small wrong answers | stale workaround | `backend/app/api/v1/users.py:119`, `backend/app/services/blog_service.py:178`, `backend/app/api/v1/recommendations.py:752`, `frontend/src/components/calendar/CalendarView.tsx:550` | Thread the calls, count without rows, fix the edge cases. | Untangled in `cb5dc13` and `d9bedf8`. Passed: 5,362 backend tests |

## Progress log

| Date | Note |
|------|------|
| 2026-12-24 | Baseline on `672769e`: web, admin, and root checks pass. Backend: 4,487 passed, 4 skipped, 1 failed. The failure is `test_sync_stripe_subscription_persists_price_status_period_and_cancel_flag`. Its fixed period end (15 January 2027) is now earlier than today plus 30 days, so knot 3's staleness rule drops it. |
| 2026-12-24 | Knot 1 reproduced: a correctly signed `customer.subscription.updated` event through the real route returns HTTP 500, `AttributeError: get`, with stripe 15.3.0. |
| 2026-12-24 | Two urgent fixes went to `main` on the owner's word: item and outfit deletion took the files of the whole closet (`b21e00d`), and updates with `null` erased data (`5d5138b`). This branch is rebased on both. |
| 2026-12-25 | Each knot was tested on its own commit, then the later commits in groups. No knot was rolled back. |
| 2026-12-25 | The last independent review found one major problem, already in `main`: a database outage answered 401 and signed people out. Fixed, with two smaller ones: a deleted item came back with its regenerated photo, and an edit of a saved import item blocked Approve. |
| 2026-12-25 | A clean clone with fresh installs passes the full check set: 5,748 backend tests (95% coverage), 863 web, 381 admin and 743 mobile tests, 16 admin browser journeys, 12 search-engine checks, and every build. |

## Decision log

| Date | Decision | Why |
|------|----------|-----|
| 2026-12-24 | Stop tracking `flutter/lib/l10n/generated/`. | Owner decision. Flutter rebuilds it from the ARB files. |
| 2026-12-24 | Fix all five hierarchy and density problems, layout included. | Owner decision. |

## Measured speed

The real handlers, before (`672769e`) and after, with a fake database that waits
50 ms per call and sends its answer at 100 Mbit/s. Median of 7 runs. These are
not production times.

| Path | Before | After | |
|------|-------:|------:|---:|
| 20 people load their profile at once | 1,062 ms | 256 ms | 4.2x |
| Match clothes, 300-item closet | 279 ms | 70 ms | 4.0x |
| Complete the look, 300-item closet | 247 ms | 67 ms | 3.7x |
| Similar items, 300-item closet | 227 ms | 115 ms | 2.0x |
| Admin blog list, 500 posts | 378 ms | 62 ms | 6.0x |
| Import status, 900 photos | 110 ms | 55 ms | 2.0x |

The largest gain is not in the table: the server no longer stops for everyone
while one profile is read (50 ms before, about 1 ms after).

## Owner decisions

- Photoshoot aspect ratio is accepted and stored but never used.
- Most mobile Settings switches report "Saved" but the backend drops the fields.
- Releasing a lapsed store purchase to another account; checkout after a lapsed store plan; which return URLs Stripe checkout may use.
- Webhook retries acknowledged during a live lease; photoshoot quota lost on restart (needs a migration).
- Outfit search and Dashboard totals that cover only loaded pages.
- Embedding API routes with no first-party caller; the Railway source repository name; the Flutter legacy save path; image cache lifetime; two unused review prompts.

## Verification

```bash
cd backend && .venv/bin/ruff check . && .venv/bin/python -m pytest
cd frontend && npm run lint && npm test && npm run build
cd admin && npm run lint && npm run typecheck && npm test && npm run check:schema && npm run build
cd flutter && flutter gen-l10n && flutter analyze && flutter test --exclude-tags golden
python3 scripts/check_architecture.py && python3 scripts/check_docs_structure.py
```

## Deferred debt

Items pushed to `docs/exec-plans/tech-debt-tracker.md`:

- TD-158: rules that hold only inside one server process (needs a migration).
- TD-159: finished photoshoot and extraction jobs keep their files for ever.
- TD-160: seven scripts change production on a bare run.
- TD-161: translations need a native reader; `ca` and `ms` are almost untranslated on the web.
- TD-162: gaps in the test database double.
- TD-163: edits that cannot clear a field, or send photos twice.
