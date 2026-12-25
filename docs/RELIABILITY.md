# Reliability

Status: verified  
Last updated: 2026-12-25

The [user-story ledger](./product-specs/user-story-ledger.md) is the source of
truth for verification status. Current tests are primarily unit/service/widget
tests; they do not prove hosted Supabase, proxy buffering, external-provider,
Stripe, browser-E2E, mobile integration, or production-load behavior.

## Health and readiness

- `GET /health` reports liveness (and `rss_mb` + deploy `commit` SHA).
- `GET /ready` reports schema readiness.
- Startup should not block indefinitely on optional subsystems; see lifespan tests.

## Referral redemption durability (2026-08-04)

- `redeem_referral` persists `users.referred_by_code` before the atomic RPC;
  transient failures (missing RPC from unapplied migrations 022/026, dead
  pooled connections) are retried by `process_pending_referral` on the next
  login/oauth sync — redemptions are no longer silently lost at signup.
- Boot probe `missing_referral_rpcs` logs a runbook hint when the referral
  RPCs are absent (same policy as the quota-RPC probes).
- Referral credit activation/extension/stacking semantics live in
  `apply_referral_credit_atomic` (migration 033); banked months for paying
  subscribers are tracked in TD-062.
- Repair past silent drops: `backend/scripts/repair_pending_referrals.py`
  (idempotent; re-calls the atomic RPC per candidate).

## Long-running AI jobs

- Batch extract, photoshoot, and social import use **job stores + SSE** rather than single multi-minute HTTP requests for multi-image work.
- Extract / generation concurrency caps (batch extraction service):
  - `EXTRACTION_SEMAPHORE = 3` (Agnes-style gateways 429/503 under parallel multi-MB vision POSTs)
  - `GENERATION_SEMAPHORE = 3` (caps peak base64 buffers on the single worker)
- Job memory caps exist—respect them when adding new in-memory job types (`test_job_memory_caps.py`).
- Photoshoot concurrency default raised to **4** on 2026-08-03 (was 2, see
  `docs/exec-plans/active/2026-08-03-photoshoot-speed.md`). Worst case is
  2 jobs × 4 = 8 in-flight photoshoot generations, bounded by the
  process-wide `image_gen_slot()` (`AI_GENERATION_CONCURRENCY`, default 30),
  per-image durable-URL upload at generation time, and terminal payload
  release. Watch `log_memory` / `/health` RSS (current RSS via VmRSS) after
  deploy; reference photos are still downscaled before gen to limit RAM.
- Railway single-worker process: OS `Killed` after AI bursts usually means OOM.
  - Code mitigations: downscale payloads, job caps, HTTP/1.1 AI client, lower AI semaphores, release base64 after use.
  - 2026-08-03 deep pass (see `docs/exec-plans/active/2026-08-03-512mb-memory-budget.md`):
    - `/health` and `log_memory` report **current RSS** (`VmRSS` from
      `/proc/self/status`; getrusage fallback on macOS) — `ru_maxrss` was the
      all-time peak and never decreased, so it hid whether memory actually
      returned to baseline.
    - CPU-bound image work (downscale, bbox crop, matte, storage validation)
      runs on a **bounded executor** (`app/core/image_executor.py`,
      `IMAGE_PROCESS_WORKERS`, default 4). `asyncio.to_thread` uses the
      default pool sized to host cores (up to 32 on Railway), which let that
      many full-res decodes run concurrently.
    - Reference images travel **bare base64** through multimodal messages;
      the OpenAI-compatible path wraps to a data URL only at wire
      serialization and Gemini sniffs the mime from the first bytes. No
      full-size data-URL copy per image per call.
    - Job lifecycle frees payloads at the right time: per-image source base64
      is released as each extraction finishes, generated images are uploaded
      to a storage URL at generation time, and terminal job state drops
      `generated_image_base64` (upload failure keeps it). SSE live events
      still carry base64; history/status are URL-only.
    - SSE subscriber queues enforce a **byte budget**
      (`SSE_QUEUE_MAX_BUFFERED_BYTES`, default 16 MB) on top of the 100-event
      cap; `event_history` stores base64-stripped, bounded events.
    - Stored exceptions drop their tracebacks (`__traceback__ = None`) so
      `ParallelResult.error` cannot pin multi-MB frame locals.
    - Allocator + GC: `MALLOC_ARENA_MAX=2`, `MALLOC_TRIM_THRESHOLD_=0`,
      `gc.freeze()` + `gc.set_threshold(700, 5, 5)` at startup, one
      `gc.collect()` after background startup.
  - Memory targets: baseline ≤ ~250 MB, storm peak < ~450 MB on the 512 MB
    instance, RSS returns to baseline after jobs finish.
  - If kills continue after those: **raise Railway instance memory**.
  - Idle RSS above ~350 MB after completed jobs is a smell; check unreleased job maps / caches.

## AI providers

- Circuit/health behavior in `ai_provider_health_service`.
- Default chat `max_tokens` is **32768** (configurable via `AI_MAX_OUTPUT_TOKENS`; both providers support >=64K output). The old hardcoded 4096 default truncated large structured extractions. Structured-output (`response_format`) calls raise `AIServiceError` on `finish_reason="length"` instead of returning truncated JSON that parses to empty results.
- Chat and image paths retry transient HTTP statuses: **408, 429, 500, 502, 503, 504** (500/504 = edge timeouts on slow vision POSTs).
- **Provider-side concurrency is its own gate.** `AI_IMAGE_PROVIDER_CONCURRENCY` (default 15) caps how many image requests are in flight at the shared gateway, inside the process-wide `AI_GENERATION_CONCURRENCY` (memory) ceiling. Without it a 30-wide batch asked for more parallelism than the gateway allows and every item past its cap was rejected (2026-09-17). The gate wraps the outbound image POST only — never local post-processing — and is always acquired inside a generation slot.
- **A concurrency rejection is overload, not a provider failure.** Bodies naming the gateway's own cap are retryable: non-2xx rejections retry via the transient path, and 200 envelopes carrying the marker with no images retry inside the image POST wrapper; both back off ~2 s (a sub-second retry just re-enters the full queue), and are recorded via `record_result(..., overload=True)`: they neither advance nor reset the consecutive-failure streak, and install a short 10 s cooldown instead. Overload admission is evaluated before the 60 s health TTL; the jittered breaker cooldown is clamped to the 300 s cap.
- **The circuit breaker cooldown is adaptive**: 20 s at the threshold, doubling per extra consecutive failure, capped at 300 s, ±25% jitter. The old flat 120 s blocked everyone on that provider key for two minutes after a single blip and retried a genuinely dead provider only every two minutes. Probe-written entries keep working; entries with no recorded cooldown fall back to 120 s. The *effective* window is `max(60 s cache TTL, cooldown)`: a cached status inside its TTL is returned before the breaker is consulted, so a 3-4 failure streak (20 s/40 s) waits out the TTL and only 5+ failures extend past it.
- **One real provider call records exactly one outcome.** In `AIProviderService.chat` success is recorded only after the response parses, and a handler that records a failure marks the exception (`AIServiceError.health_recorded`) so the generic handler does not record it again on the way out; before this, a 200 whose body could not be parsed recorded a success (resetting a genuine failure streak) and then a failure for the same call (TD-108). `GeminiProvider.chat` follows a deliberately different rule: it records success as soon as the network call returns, so a blocked/truncated body that fails to parse is request-level, not counted as an availability failure (see the comment on its `else:` branch). Both record at most one outcome per call.
- Retry budget (layers **multiply**, count both before raising either):
  - Provider layer: one internal retry per attempt, and the image/chat fallback adds a second attempt — **up to 4 POSTs** per `chat()`/images-API call.
  - Call-site layer: `with_retry(..., max_retries=1)` adds one more round for most callers (up to 8 POSTs per failing call); batch product-image generation uses `max_retries=2` (parity with the extraction leg, so up to 12 POSTs per item) because a full gateway queue is exactly the case one extra round recovers from.
  - 12 POSTs per item is only tolerable because the provider gate bounds how many of them are actually in flight (`AI_IMAGE_PROVIDER_CONCURRENCY`) — the old 3×3 = 12 amplification was a *load* problem on the gateway. Do not add retries at a third layer, and do not raise both layers of one path at once.
- Permanent 4xx (auth, policy, bad model) set `AIServiceError(retryable=False)` and **fail fast** through outer `with_retry` via `is_retryable_error`. "200 with no images" is classified retryable (silent moderation refusal — worth one more round / the fallback model).
- Image generation: primary → fallback model on transient errors; fail fast on policy/auth errors.
- AI HTTP client uses **HTTP/1.1**; `LocalProtocolError` / `RemoteProtocolError` rebuild the pooled client and retry.
- Prefer message text that includes `status=` + body snippet so Railway/log UIs that only show `message` still surface the cause.

## Rate limiting

- IP / request rate limit helpers exist; tests cover race and client IP extraction.
- Do not disable rate limits in production configs without a decision log entry.

## Client expectations

- A 401 means the session was refused and makes the apps sign the person out. When the database gives no answer about
  the profile, `get_current_user` answers a 503 (`AUTH_PROFILE_LOOKUP_ERROR`, `AUTH_PROFILE_ERROR`) instead.
- Web: token refresh queue on 401; background job UI (`jobUiStore`) for multi-step AI.
- Duplicate checks: use `checkDuplicatesQueued` (3-slot concurrency queue) during batch save—not unbounded parallel embedding calls. Per-card one-shot keys live in `ExtractedItemCard`, not the queue itself.
- Empty wardrobe: server short-circuits `POST /items/check-duplicates` without embedding/Pinecone.
- Clients may save wardrobe items using original photos if studio images are still generating.

## Error tracking

| App | SDK | Status |
|-----|-----|--------|
| Backend (FastAPI) | `sentry-sdk[fastapi]` | **Integrated 2026-08-31.** Initializes from `SENTRY_DSN` (empty = fully disabled) in `app/core/sentry_config.py`; release is `RAILWAY_GIT_COMMIT_SHA`, environment from `is_production()`. Unhandled 500s are captured explicitly by `unhandled_exception_handler` (a catch-all handler intercepts errors before Sentry's middleware integration sees them) with the request correlation ID as a tag. `/health` + `/ready` transactions are dropped so probes never consume quota. |
| Frontend (React) | `@sentry/react` | **Integrated 2026-07-25.** Initializes only when `VITE_SENTRY_DSN` is set. `ErrorBoundary.componentDidCatch` reports to Sentry. Add the DSN to the deployment environment to activate. |
| Flutter (mobile) | `sentry_flutter ^9.0.0` | **Fully integrated.** Initializes from `EnvConfig.sentryDsn`; wraps `runApp` in `SentryFlutter.init` with `runZonedGuarded` for uncaught async errors. |

## Verification boundaries and residual debt

- The bounded repository harness is `./scripts/check_all.sh`; it runs the
  architecture, docs, theme, backend lint/tests, web lint/tests, and Flutter
  analyze/tests checks when their existing toolchains are available. It never
  starts Docker or local Supabase. The web build is opt-in because its prebuild
  writes tracked `frontend/public/sitemap.xml`.
- Batch extraction and asynchronous photoshoot jobs persist ownership-scoped
  metadata, progress, and final storage URLs in hosted Supabase. A process
  restart does not resume an active provider call; the event stream
  ends with `job_failed` and an "interrupted by a server restart" message. Social-import workers
  remain process-local, and synchronous photoshoot generation plus advisory
  cancellation remain known contract gaps (TD-009/TD-018/TD-019).
- Provider garment-reference count remains unverified and the current backend
  caps resolved references at 12 (TD-033); SSE terminal names and status enums
  still differ between streams (TD-020/TD-021).
- The Flutter dashboard now isolates optional streak loading from the main
  dashboard request (TD-034 resolved). The local SDK cache may still be
  unwritable in the default sandbox; verification with a writable SDK cache
  passed, while CI remains the reproducible release boundary.

## Observability (agent legibility)

- Structured request logging + correlation IDs.
- Log files under `backend/logs/` for **local** agent debugging (not production).
- Production logs: Railway dashboard, or after `railway login`:
  ```bash
  cd backend && npx @railway/cli logs --since 24h
  ```
- No Dockerized local Prometheus/Loki stack in v1.
- Uvicorn writes INFO to stderr; Railway labels that `[err]`—startup lines are usually noise, not failures. Process `Killed` with no traceback is OOM.

## Failure modes to preserve

- Batch and photoshoot jobs share one lifecycle (`app/services/in_memory_job_service.py`): a job always
  reaches a terminal status in memory, even when the database is down; the row write is then retried every
  60 s and the job is not evicted before its row is terminal (after 6 h it is given up on, with an error log).
  If another worker ended the job first, that status wins and the local one is not announced. An end that was
  announced never changes; later writes only add progress to the row.
- A job's row writes and its quota release run one at a time (`job.persistence_lock`), and the release needs a
  current terminal row, because the RPC counts the generated images in it. `reserved_generations` is written
  only when the row is created. The store lock is never held across a database call.
- Batch and photoshoot reconnects get past events directly from the generator, not through the bounded live
  queue: images without a URL keep their base64 in history and would exceed its byte budget.
- A batch or photoshoot job whose process is gone is reported as failed ("interrupted by a server restart") by
  both the event stream and `/status`. The row is not changed, because another worker may be running the job,
  and it is read again on every request, so an end written there is reported instead. Once nobody has written
  to the row for 30 minutes, the cleanup tick ends it as `failed` and returns the unused generation quota.
- Both job event routes share one stream (`app/api/v1/job_events.py`); `test_job_sse_wire.py` pins its bytes.
- Only jobs with a pipeline in this process use one of the two slots per engine. A full engine answers 429
  `SERVER_BUSY`, never the user's own plan-limit code.
- A social import run holds its per-job lock only while it reads and writes the review slots, never during a
  provider call, so approve, reject and sign-in return at once. Cancel writes `cancelled` and stops the run
  before it waits for anything, then cleans up. A run decides under
  the lock that nothing is left to do and ends without waiting again, so an approval is never missed.
- Two instances share an import while a deploy overlaps them. A photo in `processing` is taken over only when
  it started more than 10 minutes ago, with a compare-and-set on its start time. After a crash, the photo that
  was being processed therefore continues after up to 10 minutes. A graceful shutdown puts it back to `queued`,
  and the next status read on any server goes on with the import at once: it starts a run when the import has work
  left, no photo is in `processing` and no capacity retry is pending. An interrupted discovery waits the 10 minutes.
- An approval can fail at any write and be repeated: the wardrobe item takes the id of the import item, rows that
  exist are not overwritten, and the generated image is copied and deleted only after `saved` is written.
  Items that could not be saved stay up for review with their photo, the others are saved, and approve answers 503
  with how many failed. The web app repeats a 503 twice by itself. A successful answer lists all saved items of the
  photo, also those of an earlier attempt.
- While it saves, an approval marks the photo (`metadata.saving_since`) and then reads the job status; a cancel
  writes the status and then reads the marks. So of two instances one always sees the other: the approval stops, or
  the cancel leaves the images to the approval, which cleans up when it ends. During a save, a reject and a second
  approval answer 409: every review write is a compare-and-set on the mark, so only the approval that wrote a mark
  takes it off. A mark older than 10 minutes (the server died) is ignored, and a cancel that met one cleans up again
  after that time (a timer in the process: a restart in between loses it, and the images then stay until account
  deletion).
- What was extracted from an import photo is stored in the photo row (`metadata.pending_extraction`) until the photo
  is delivered. A run that takes up an interrupted photo makes only the items that have no image yet, so a restart
  neither repeats the extraction nor adds items twice.
- An import paused by the daily limit resumes on a status read only when the remaining quota covers the next
  photo with all its items; otherwise each read would resume and pause it again.
- A delivered import photo stays delivered: errors after that are logged, and `failed` is written only while the
  photo is still `processing`.
- Stale-import recovery (10 min without a write, or handed back as above) skips jobs that have a live run or only wait for the user's review.
- Social import quota: a photo's unused reservation is returned once, when its processing ends for any reason
  (including cancel), and only on the UTC day it was made. A generation call the provider answered stays
  charged, even with an error; a capacity refusal is free because the retry reserves again.
- The social import event stream ends with the job's terminal event when the job has finished, also on a
  reconnect that has nothing left to replay.
- Clear error JSON with codes for clients.
- SSE event streams should not silently die without a terminal error/complete event when the server knows the job failed.
- A retried write must be safe to replay: `execute_with_reconnect` only wraps reads, upserts on a client-minted PK, or idempotent RPCs (2026-09-17: replaying a plain insert 23505'd on `item_images_pkey`).
- A failed item create must never destroy the only copy of the uploaded image: promotion copies tmp → canonical, the rollback deletes canonical objects only, and tmp sources are removed **after** the rows commit (2026-09-17: move-then-rollback left both copies gone, so the client's retry 503'd with `NoSuchKey` forever).

## SSE fan-out policy (decided 2026-07-26)

One rule for all three event streams, in `app/utils/sse_queue.py`:
**bounded queue (100), `put_nowait`, and drop the subscriber on `QueueFull`**
with a single terminal `stream_overflow` event.

The failure this replaces was the same decision answered two opposite ways.
Batch used a bounded queue with `await queue.put`, so a client that stopped
reading back-pressured the **extraction pipeline** rather than itself.
Photoshoot and social import used unbounded queues fed with base64 image
payloads, so the same client grew RSS instead. `remove_subscriber` cannot
rescue either: it only runs in the SSE generator's `finally`, which a client
that never reads never reaches.

A slow client degrades **itself** — never the pipeline, never the process.

`stream_overflow` is deliberately distinct from `job_failed`: the clients act
on `job_failed` (the Flutter photoshoot controller resets to the configure
step, batch cancels its subscription), and the job is still running with
images already billed. It is server-side terminal only; clients see a plain
stream close and recover through their existing replay / `/status` path.

All three responses carry `ping=15` and `X-Accel-Buffering: no` /
`Cache-Control: no-transform`. The app-level 30s heartbeat is longer than many
proxy idle timeouts, so it is not sufficient on its own.
