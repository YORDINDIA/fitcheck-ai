# Development Setup

Last updated: 2026-12-24

## Overview

This guide covers local development for the full FitCheck AI repository.
See the [clean-checkout audit](setup-audit.md) for reproduced failures, fixes,
and verification limits.

Important project rules:
- Do not use Docker for local development.
- Use hosted Supabase (do not run Supabase locally).
- A fresh clone contains templates, not credentials. Preserve any existing
  workspace env files; never overwrite them with templates.

## Prerequisites

- Git, Bash, and curl (used by the combined runner). Commands below use a POSIX shell on Linux/macOS (Windows: WSL).
- [Python 3.12](https://www.python.org/downloads/), with pip and venv support.
  On Debian/Ubuntu, install `python3.12-venv` if venv reports missing ensurepip.
  The instructions use `python3.12` explicitly; an unversioned `python` may
  not exist or may select another interpreter.
- A C compiler and Python 3.12 development headers: the pinned `pyswisseph`
  builds a native extension. On Debian/Ubuntu with distro Python 3.12:
  `sudo apt-get update && sudo apt-get install -y build-essential python3.12-dev python3.12-venv`.
  On macOS, install Xcode Command Line Tools (`xcode-select --install`) and
  Python 3.12 from python.org or your package manager.
- [Node.js 24 LTS](https://nodejs.org/en/download), including npm.
  The locked Supabase/React Router packages require at least Node 20;
  the former Node 18 recommendation is unsupported.
- Hosted Supabase project for authenticated app use, not unit tests.
- Optional: Flutter SDK; Pinecone and AI provider keys for their respective flows.

Check the tools, then clone:

```bash
git --version
python3.12 --version
node --version
npm --version
git clone https://github.com/YORDINDIA/fitcheck-ai.git
cd fitcheck-ai
```

All following shell blocks start at the repository root unless stated otherwise.
Subshells `(cd ... && ...)` keep your terminal at the root between steps.

## First verification (no service credentials)

```bash
(cd frontend && npm ci && npm run lint && npm test && npm run build)
```

Expected: lint passes, Vitest passes, and the production bundle is generated in
`frontend/dist/`. Build scripts optionally fetch public blog metadata; failure
to reach the blog API is non-fatal. Local/preview builds do not submit IndexNow
notifications (both `CONTEXT=production` and `NETLIFY=true` enable submission).

## Environment Files

Reference templates:
- Backend: `backend/.env.example`
- Frontend: `frontend/.env.example`
- Admin: `admin/.env.example`
- Flutter: `flutter/.env.example`

For app development (not the credential-free checks), copy templates without
overwriting existing files:

```bash
test -e backend/.env || cp backend/.env.example backend/.env
test -e frontend/.env || cp frontend/.env.example frontend/.env
```

Fill backend Supabase URL, publishable key and secret key using a **development**
project's API settings. Mirror only URL and publishable key into the frontend's
`VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`. Never expose the secret
key to the browser. See the backend template for JWT, encryption, object-storage
and optional provider settings. Template placeholders are not working credentials.
Configure Supabase Auth redirect URLs for your local web callback
(`http://localhost:3000/auth/callback`) when using OAuth.

Backend loads environment values from:
- `backend/.env`
- repository root `.env`

## 1. Backend Setup

```bash
(cd backend && python3.12 -m venv .venv &&
  .venv/bin/python -m pip install -r requirements.txt)
```

Run backend:

```bash
(cd backend && .venv/bin/python -m uvicorn app.main:app --reload --port 8000)
```

Backend URLs:
- API root: `http://localhost:8000`
- Swagger: `http://localhost:8000/api/v1/docs`
- ReDoc: `http://localhost:8000/api/v1/redoc`
- Health (liveness): `http://localhost:8000/health`
- Readiness (schema check): `http://localhost:8000/ready`

## 2. Frontend Setup

```bash
(cd frontend && npm ci && npm run dev)
```

Frontend URL:
- App: `http://localhost:3000`

Frontend env keys used (from `frontend/.env.example`):
- `VITE_SUPABASE_URL`
- `VITE_SUPABASE_PUBLISHABLE_KEY`
- `VITE_API_BASE_URL` (optional — leave empty for dev; the Vite proxy serves
  same-origin `/api/v1/...`, avoiding CORS preflights)
- `VITE_ENABLE_SOCIAL_IMPORT` (feature flag for social import routes)
- `VITE_ENABLE_GAMIFICATION` (feature flag for streaks/achievements; default off)
- Optional: `VITE_PUBLIC_POSTHOG_KEY` / `VITE_PUBLIC_POSTHOG_HOST`
  (analytics), `VITE_SENTRY_DSN` (error tracking), `VITE_BLOG_ADMIN_EMAILS`
  (admin blog access)

## 3. One-Command Web + API Startup

After installing both apps and filling their env files, from repo root:

```bash
./run-dev.sh
```

This starts:
- backend on `:8000`
- frontend on `:3000`

## 4. Supabase Schema Initialization

1. Open your Supabase SQL Editor.
2. Apply **all** migrations in numeric order from
   `backend/db/supabase/migrations/`. List the current files with
   `ls backend/db/supabase/migrations/*.sql | sort`; do not rely on a fixed
   migration count. Note that `002` has two files:
   `002_astrology_profile.sql` and `002_user_profile_trigger.sql`. Do not skip any: the backend treats a
   partial schema as broken (`GET /ready` fails closed on missing
   tables/columns).
3. Every migration is **re-runnable**: a partial or repeated application
   must not abort. Postgres has no `CREATE TRIGGER/POLICY IF NOT EXISTS` or
   `ADD CONSTRAINT IF NOT EXISTS`, so each file guards those statements with
   drop-then-create / drop-then-add (`DROP TRIGGER|POLICY|CONSTRAINT IF
   EXISTS …` before the `CREATE`/`ADD`), seed `INSERT`s use
   `ON CONFLICT … DO NOTHING`, and every top-level `UPDATE`/`DELETE` sits
   inside a `DO $$` block (often with a column-existence guard, so DML that
   references a column a later migration drops — e.g. the `date_of_birth`
   backfill — cannot 42703 a rerun). The contract is enforced by
   `backend/tests/unit/test_services/test_migrations_rerunnable.py`. If an
   apply run aborts partway (e.g. a `42710 duplicate object` error from a
   pre-fix file), fix or finish the file, then re-run every not-yet-applied
   file in order — re-running an already-applied file is safe.
   (The historical 2026-08-08 database rehearsal covered 43 files; the
   static test is not proof that all current migrations were applied live.)
3. File storage does **not** live in Supabase. Uploads go to a private
   S3-compatible object-storage bucket (Cloudflare R2) configured by the
   `OBJECT_STORAGE_*` vars in `backend/.env.example`
   (`OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_REGION` (keep `auto`),
   `OBJECT_STORAGE_ACCESS_KEY_ID`, `OBJECT_STORAGE_SECRET_ACCESS_KEY`,
   `OBJECT_STORAGE_BUCKET`). There is no `SUPABASE_STORAGE_BUCKET` setup step:
   the legacy Supabase Storage buckets are not created by migration 001 anymore
   and migration 048 drops them on existing environments (rerunnable, storage
   schema guarded). Create the R2 bucket, an S3 API token, and a CORS policy on
   the bucket allowing your web origins (the frontend `fetch()`es image URLs for
   download/share and reads one through a canvas). Only the `OBJECT_STORAGE_*`
   names are read; provider-specific names (`R2_*`, `AWS_*`) are not aliased.

   Key layout: user content lives under `users/{user_id}/...` (private, owner
   = segment 1), previews under `users/{user_id}/tmp|generated/...` (staging;
   job and import rows may point at them, saved items never do), and public no-auth assets under
   `public/{group}/...` (`banners|landing|blog|static`). The single grammar
   owner is `backend/app/core/storage_keys.py` (minters, `parse_key`,
   `key_from_path`); `infra/images-worker/worker.js` mirrors the allowlist.

   Image serving is configured by (`backend/app/core/config.py`):
   - `OBJECT_STORAGE_PRESIGN_TTL` — presigned GET URL lifetime before it
     rotates on the next refetch (default `3600` seconds). URLs are
     short-lived by design; the DB stores `storage_path` keys, never URLs.
   - `IMAGE_SERVING_MODE` — `presigned` (default) materializes a short-lived
     presigned GET URL per read; `worker` emits stable path-only URLs
     (`IMAGE_CDN_BASE_URL` + `/{storage_path}`) served by the Cloudflare
     Worker in `infra/images-worker` (validates the app JWT + per-user path
     ownership, edge-cached). Flip only after the Worker + custom domain are
     deployed.
   - `THUMBNAIL_SERVING` (default off) — when on, read paths emit
     `thumbnail_url` pointing at a separate downscaled object
     (`{storage_path}_thumb`). Uploads always create the thumb variant; run
     `backend/scripts/generate_thumbnails.py` to backfill pre-existing objects
     before flipping this on.

Quick schema verification after backend starts:

```bash
curl -sS http://localhost:8000/ready
```

Expect `"schema_ready": true` (and `"status": "ready"`). `/ready` fail-closes:
a missing table/column from any migration reports `not_ready`, and in DEBUG
mode the response lists the gaps under `missing_tables`. `/health` is a pure
liveness probe (status/service/version/commit/rss_mb, no DB/network I/O) and
does **not** carry `schema_ready`; `/api/v1/health` exists as a compatibility
alias of `/health` (see `backend/app/api/v1/health.py` and
`backend/app/main.py`).

## 5. Flutter Setup (Optional)

```bash
(cd flutter &&
  (test -e .env || cp .env.example .env) &&
  flutter pub get)
```

Run with explicit defines:

```bash
(cd flutter && flutter run \
  --dart-define=API_BASE_URL=http://localhost:8000 \
  --dart-define=SUPABASE_URL=... \
  --dart-define=SUPABASE_ANON_KEY=...)
```

Use Flutter 3.47.5 (CI version). The `.env` asset is required even with
dart-defines. See [Flutter setup](../../flutter/README.md) for SDK and device
networking prerequisites. Fill only public client credentials in this file.

## 6. Validation Commands

- Backend tests (no hosted credentials required): supply the same dummy values
  as CI because settings are validated during test collection. Tests block
  outbound network by default; these placeholders are **not** app credentials.

```bash
(cd backend &&
  SUPABASE_URL=https://ci-placeholder.supabase.co \
  SUPABASE_PUBLISHABLE_KEY=ci-placeholder-publishable-key \
  SUPABASE_SECRET_KEY=ci-placeholder-secret-key \
  SUPABASE_JWT_SECRET=ci-placeholder-jwt-secret-at-least-32-characters \
  .venv/bin/python -m pytest)
```

- Frontend lint and build:

```bash
(cd frontend && npm run lint && npm test && npm run build)
```

- Flutter tests:

```bash
(cd flutter && flutter test --exclude-tags golden)
```

## Troubleshooting

- `schema_ready: false` on `/ready`:
  - Re-run missing Supabase migrations in numeric order (use the current migration directory listing).
  - If the log says `failed for a non-schema reason (code=504)`, it is a
    Supabase Gateway Timeout, not a missing table. Retry `/ready`; do not
    re-apply `001_full_schema.sql`.
- `Config issue at startup` on Railway (2026-09-13 RCA):
  - `AI_ENCRYPTION_KEY` empty: `openssl rand -hex 32`, set in Railway env.
  - `STRIPE_SECRET_KEY` + 4 `STRIPE_*_PRICE_ID` missing: create prices in
    Stripe Dashboard, set all five or web checkout 503s.
  - `ENABLE_GIFT_VOUCHER_CREATION` incomplete: set `GIFT_TOKEN_SECRET` plus
    3 `STRIPE_GIFT_PRO_*_PRICE_ID`, or set the flag to `false`.
  - Verify: redeploy, startup log shows zero `Config issue` lines.
- `401` from API with valid login:
  - Check frontend token storage and refresh flow (`frontend/src/api/client.ts`).
  - `POST /auth/refresh` 401 with `AUTH_REFRESH_FAILED` means the refresh
    token is expired or already rotated. Sign in again; do not retry the
    same refresh token in a loop.
  - `POST /auth/refresh` 503 (`AUTH_REFRESH_UNAVAILABLE` or
    `AUTH_REFRESH_TIMEOUT`) means Supabase gave no verdict on the token. The
    session is still valid; try again.
  - `GET /photoshoot/demo/{id}/status` 404 means the job expired or the
    poll came from a different egress IP (demo ownership is IP-hashed).
    Restart the demo from the same network.
- CORS issues:
  - Confirm `BACKEND_CORS_ORIGINS` and `FRONTEND_URL` in backend env.
- Social import routes missing:
  - Confirm `ENABLE_SOCIAL_IMPORT=true`.
