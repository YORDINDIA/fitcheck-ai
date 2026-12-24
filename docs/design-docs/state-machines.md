# State machines

Last updated: 2026-12-24

Thirty places keep a state and move it. This page says which states there are,
who writes them, which moves are illegal, what stops an illegal move, and what a
crash leaves behind. The proofs are in
[invariants.md](../references/invariants.md).

**How a move is enforced**, strongest first:

- **table**: a transition table or a function; anything else is refused
- **SQL**: a condition in the statement, a lock or an index
- **rule**: one function decides, but nothing lists the moves
- **convention**: each writer has to be right

| # | Machine | Lives in | Enforced by |
|---|---|---|---|
| 1 | [Subscription](#1-subscription) | `subscriptions` | rule |
| 2 | [Batch extraction job](#2-batch-and-photoshoot-jobs) | memory and `extraction_jobs` | rule, SQL |
| 3 | [Photoshoot job](#2-batch-and-photoshoot-jobs) | memory and `photoshoot_jobs` | rule, SQL |
| 4 | [Import job](#4-import-job) | `social_import_jobs` | SQL for the end, else convention |
| 5 | [Import photo](#5-import-photo) | `social_import_photos` | SQL |
| 6 | [Gift voucher and payment](#6-gift-voucher) | `gift_vouchers` | SQL |
| 7-18 | [Other backend machines](#other-backend-machines) | | |
| 19-25 | [Web and admin](#web-and-admin) | | |
| 26-30 | [Mobile](#mobile) | | |

## 1. Subscription

Writers: `SubscriptionService.sync_stripe_subscription` and the release of an
ended Stripe subscription, `sync_iap_subscription`, `cancel_subscription`, the banked referral credit, and the SQL
functions for promo codes (049), referrals (050) and trials by an admin (063).

```mermaid
stateDiagram-v2
    [*] --> free
    free --> trial: promo, referral, admin
    free --> active: purchase
    trial --> active: purchase
    trial --> free: trial ends
    active --> active: renewal, plan change
    active --> past_due: payment failed
    past_due --> active: paid
    active --> free: refund, or period over
    past_due --> free: subscription ended
```

| Move | Stopped by |
|---|---|
| Older event over a newer period | One staleness rule: store events by period start, Stripe by rank of its current state |
| Event of an old purchase ends the current plan | The update repeats the purchase id |
| Loss event ends a trial that we granted | Same rule; no purchase pays for it. The trial of a Stripe subscription ends with that subscription |
| Stripe write over a live store plan | Condition in the update |
| Two workers in the wrong order | **Nothing**: see the counterexample in the invariants |

`free` after a period is not written. `effective_plan_type` reads the dates, so a
missed event cannot leave somebody on a paid plan. **Crash:** the event stays
unfinished and its lease runs out; the provider's next attempt repeats it.

## 2. Batch and photoshoot jobs

Machines 2 and 3 are one engine, `InMemoryJobService`, with one store,
`JobPersistenceStore`. `_finish` is the only way to an end.

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> running
    running --> running: batch extracts, then generates
    running --> completed
    pending --> failed
    running --> failed
    pending --> cancelled
    running --> cancelled
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

`running` is `extracting` and `generating` for a batch, `processing` for a
photoshoot.

| Move | Stopped by |
|---|---|
| Out of an end | `_finish` in memory; each row write compares the last known status |
| Complete after another server cancelled | The status in the row wins and is taken over |
| Two ends announced | One event, for the status that won |

An end always happens in memory. If the row cannot be written, the cleanup tick
tries again and keeps the job. **Crash:** the row says it is running. Polls and
the event stream answer "failed"; a row nobody wrote to for 30 minutes is then
ended as failed, and unused batch quota is returned.

## 4. Import job

Writer: `SocialImportPipelineService`, always through
`SocialImportJobStore.set_job_status` or `update_job` with `exclude_statuses`.

```mermaid
stateDiagram-v2
    [*] --> created
    created --> discovering
    discovering --> awaiting_auth: private profile
    awaiting_auth --> processing: signed in
    discovering --> processing
    processing --> paused_rate_limited: daily quota used
    paused_rate_limited --> processing: quota covers the next photo
    processing --> created: restart before discovery ended
    discovering --> created: restart
    processing --> completed
    note right of completed
        Every live state can also go to
        failed or cancelled
    end note
```

| Move | Stopped by |
|---|---|
| Out of an end | `exclude_statuses` in the update |
| Two active imports beyond the limit | `create_social_import_job` (028) counts under a lock |
| Between live states | Convention: one run per job in a process, and a second server takes over only an abandoned photo. The web client accepts any status while the import is live |

**Crash:** a graceful stop puts its photo back in the queue. After a hard stop, a
status read more than 10 minutes later starts the run again from the saved
position. An ended import deletes its stored credentials; if that failed, they
go when they expire, at the next run or start.

## 5. Import photo

One photo waits for review and one is prepared behind it.

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> processing: claim
    processing --> awaiting_review
    processing --> buffered_ready: another one waits
    buffered_ready --> awaiting_review
    processing --> queued: stop, quota used
    processing --> failed
    awaiting_review --> approved
    awaiting_review --> rejected
    buffered_ready --> approved
    buffered_ready --> rejected
```

| Move | Stopped by |
|---|---|
| Two workers take one photo | The claim compares `queued`; a takeover compares the start time and waits 10 minutes |
| Review while it is processed, or twice | `_require_reviewable`, and `only_statuses` in the update |
| Reject or cancel during an approval | The approval marks the row first, then reads the job; a cancel does it the other way round |

Its items go `generated` to `edited`, then `saved` or `discarded`; `failed` stays.
An item that could not be saved keeps its state, and its photo stays under review.
**Crash** during an approval: the photo is still under review. Approving again
saves nothing twice, because the wardrobe item has the id of the import item.

## 6. Gift voucher

Two states in one row: the voucher and its payment.

```mermaid
stateDiagram-v2
    [*] --> pending: checkout
    [*] --> issued: free gift
    pending --> issued: paid
    pending --> payment_failed
    payment_failed --> issued: paid later
    issued --> claimed
    issued --> expired
    issued --> voided: refund, dispute, admin
    claimed --> revoked: refund, dispute, admin
```

Payment: `pending`, `paid` or `failed`, then `review`, `partially_refunded`,
`refunded`, `disputed`. The last two are final.

| Move | Stopped by |
|---|---|
| Claimed twice, by the buyer, after the end | `claim_gift_voucher` (061) under a row lock |
| A late refund or dispute event reopens it | The update skips `refunded` and `disputed` |
| Paid twice | The update expects payment `pending` or `failed` |

**Crash** between the voucher and its grant: a claim is one transaction. A refund
is two updates; the event is not finished, so it comes again.

## Other backend machines

| # | Machine | States and moves | Written by | Enforced by | Illegal move and crash |
|---|---|---|---|---|---|
| 7 | Gift grant | queued <-> active -> consumed; either -> revoked | `resolve_gift_entitlements` (056) | SQL: advisory lock, one active per user | A paid plan puts an active grant back in the queue with its remaining time |
| 8 | Webhook event, all three providers | processing -> processed or failed; failed -> processing | webhook routes | SQL: compare on the lease | Only the holder of the lease finishes it. Crash: free again when the lease ends |
| 9 | Quota reservation | none -> reserved -> used or returned | `ai_settings_service`, item save, job engines | SQL per statement; the state itself is a local variable, for a batch a column | A lost answer is not repeated. Crash: the count stays used, except for a batch |
| 10 | Banked referral credit | banked -> used | `_consume_banked_referral_credit` | SQL: conditional update | Not used while a renewal may still come |
| 11 | Referral at signup | code kept -> redeemed or refused -> cleared | `referral_service` | SQL: one per person | Crash: the code is still there, the next sign-in tries again |
| 12 | Promo code | none -> redeemed | `redeem_promo_atomic` (049) | SQL: one per person | One transaction |
| 13 | MCP code | pending -> bound -> used or expired | `mcp_oauth_service`, 058 | SQL: row lock | Never used twice |
| 14 | MCP refresh token | live -> replaced; any use after that ends the family | `rotate_mcp_oauth_refresh_token` (058) | SQL: row lock | Crash after the commit: the client has to connect again |
| 15 | Outfit generation | processing -> completed or failed; failed -> completed | `outfit_service.mark_generation_*` | SQL: a failure skips completed rows | A late success may replace a failure, on purpose. Crash: stays `processing` for ever |
| 16 | Calendar connection | none -> active <-> inactive | `calendar.py` | convention: a lock per user in one process | A second process can add a second row; reads take the oldest |
| 17 | Default body profile | exactly one default when any profile exists | `user_service` | convention: a lock per user and an order of writes | A crash can leave two defaults, never none; the next write repairs it |
| 18 | Shared outfit | private <-> shared -> expired | `upsert_shared_outfit`, `remove_shared_outfit` (045) | SQL: one transaction | Expiry is read from the date |

Smaller ones: a support ticket (`open`, `in_progress`, `resolved`, `closed`)
moves freely, by an admin. The circuit breaker for AI providers opens after three
failures in a row and tries again after a growing pause; it lives in memory.

## Web and admin

| # | Machine | States and moves | Lives in | Enforced by | Illegal move and reload |
|---|---|---|---|---|---|
| 19 | Batch wizard, its images and items | select -> uploading -> extracting -> generating -> review -> saving; each back to select | `batchExtractionMachine.ts` | table | An old event keeps the current step. The run survives a change of page, not a reload; the job on the server goes on |
| 20 | Photoshoot wizard | upload <-> configure -> generating -> results | `photoshootMachine.ts` | table, same as mobile | A late answer of an older run is dropped, and its job cancelled |
| 21 | Try-on and avatar upload | upload -> options -> generating -> result; idle -> uploading -> processing -> done or error | `tryOnMachine.ts` | table | An unknown event changes nothing |
| 22 | Import queue | mirror of machine 4 | `socialImportMachine.ts` | rule; a table for the page's own moves | An ended import stays ended, whatever arrives later. Any other status of the server is accepted, also outside the table |
| 23 | Sign-in session | signed in -> refreshing -> signed in, or signed out | `api/client.ts`, `lib/auth.ts` | rule: one refresh at a time, also between tabs | Only a refusal by the server signs out. An outage keeps the session |
| 24 | Gift claim and OAuth bridge | ready -> claiming -> claimed or refused; connecting -> login needed or error | `GiftClaimPage.tsx`, `OAuthBridgePage.tsx` | convention: a ref blocks the second start | The server decides; a reload asks again. The claim page still compares English error texts |
| 25 | Admin session | loading -> authed, anon or unavailable | `sessionStore.ts` | rule: a typed union | `unavailable` keeps the tokens and offers a retry |

## Mobile

| # | Machine | States and moves | Lives in | Enforced by | Illegal move and restart |
|---|---|---|---|---|---|
| 26 | Start | splash -> intro -> sign-in -> home | `authRedirect` in `router.dart` | rule: a function of the auth state | No stored step, so nothing to repair |
| 27 | Tracked extraction | running -> complete, failed or cancelled | `extraction_jobs_transitions.dart` | table | Jobs are saved. An unknown saved status counts as failed |
| 28 | Photoshoot wizard | as machine 20 | `photoshoot_machine.dart` | table, same as web | |
| 29 | Try-on | idle <-> generating | `tryOnTransition` | table | One request, no job: a restart loses the run on screen |
| 30 | Store purchase | bought -> verified, tried again, refused, or already handled | `purchase_recovery_service.dart` | rule | Completed at the store only after the server accepted it. After a crash the store delivers it again |

Two more hold no rules: the connection flag (online unless told otherwise) and
the store state of the paywall (unknown, ready, not configured, unavailable).

## Weakest points

1. Subscription: the largest machine has a rule but no table, and no protection
   between two workers.
2. Quota reservation: outside batch jobs it exists in memory only.
3. Machines 16 and 17, and the outfit wear count, rely on a lock of one process.
4. Outfit generation has no end after a crash.

When you add a state, add the move to the table and to the exhaustive test. Where
the row lives in the database, put the expected status into the update.
