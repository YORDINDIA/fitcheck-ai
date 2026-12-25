# Implicit invariants

Last updated: 2026-12-25

What the code relies on without saying so, and how sure we are of each. Written
from the December 2026 untangle; symbols, not line numbers, because lines move.

| Status | Meaning |
|---|---|
| **PROVED** | The state is finite and a test runs the real transition code on every case |
| **ARGUED** | A database constraint, one SQL statement or a lock makes it true; the argument is written down. It assumes that all migrations are applied, which only the hosted database can show |
| **TESTED** | Generated or chosen cases pass. Not a proof |
| **COUNTEREXAMPLE** | It is false. The trace is given |

Python tests are named without a path. Migrations are given by number.

## Money

| Invariant | Status | Reason |
|---|---|---|
| A store purchase pays for one account | ARGUED | Unique indexes `idx_subscriptions_apple_identifier_owner` and `idx_subscriptions_google_token_owner` (052). A second claim gets 23505 |
| One subscription row per user | ARGUED | `UNIQUE(user_id)` (007) |
| A webhook is not worked on twice at once | ARGUED | Primary key on the event id, then an update that compares `processing_started_at`. Only the holder of that lease can finish it |
| Every webhook is processed in the end | COUNTEREXAMPLE | A duplicate that arrives during a live lease gets 200. If the first worker then dies, the provider has its 200 and does not send again. Owner decision, kept |
| Late, repeated or foreign events do not change the plan that counts | TESTED | `test_subscription_event_ordering.py`: every order of each rail's events, random repeats, each old event against each current plan |
| Two events for one user on two workers apply in order | COUNTEREXAMPLE | Worker A reads the subscription from Stripe; it changes; B reads the new state and writes it; A writes the old one. The write is only guarded against a live store plan. The next event or a sync repairs it. Needs a compare on the row |
| A paid plan has a running period | TESTED | `effective_plan_type`, `test_a_paid_plan_needs_a_running_period` |
| A gift is claimed once | ARGUED | `claim_gift_voucher` (061) locks the row and leaves unless it is `issued`; one grant per voucher, unique in 056 |
| One gift is active per user | ARGUED | Index `gift_entitlement_one_active_per_user` (056) |
| A refunded gift stays refunded; a lost dispute stays lost | TESTED | The update skips `refunded` and `disputed` rows. `test_every_order_with_a_repeat_ends_in_the_same_state` |
| A person is referred once; redeems one promo code | ARGUED | `UNIQUE(referred_user_id)` (007), `promo_redemptions_user_unique` (031) |
| Two purchases of one gift with one request id are one | ARGUED | `gift_vouchers_owner_request_unique` (056) |

## Quota

| Invariant | Status | Reason |
|---|---|---|
| Use never passes the limit | ARGUED + TESTED | `reserve_ai_usage` (024, 046) compares and adds in one statement under the row lock. `DailyQuotaMachine` covers the Python around it |
| Counters are never negative | ARGUED | `GREATEST(0, …)` in 024, 029 and 055 |
| A daily reset keeps what was reserved meanwhile | TESTED | The reset compares the old date. `test_daily_reset_keeps_a_reservation_made_after_the_read` |
| Batch generation is returned once | ARGUED | `release_job_generation_quota` (055) locks the job and sets its reservation to 0 before it pays back |
| Other refunds are applied at most once | TESTED | Sent again only if the request never left. `test_refund_is_applied_once_when_its_response_is_lost` |
| Every unused reservation comes back | COUNTEREXAMPLE | A process that dies between reserve and release loses it: single extraction, photoshoot and import keep the count in memory. Batch generation is safe. At most one job per crash, and it ends with the day |
| The number shown is the number enforced | TESTED | `test_usage_screen_shows_the_limit_that_enforcement_uses` |
| `NULL` never reaches a release function | ARGUED | Every caller passes a whole number. The SQL itself would empty the counter (024, 029) |

## Jobs

| Invariant | Status | Reason |
|---|---|---|
| A finished batch or photoshoot job never changes | PROVED | `test_exhaustive_transition_table`: each status against each event, in both engines |
| Memory and row end with the same status | TESTED | `test_any_sequence_keeps_terminal_final_and_row_converges`, with failing reads, writes and lost answers |
| A finished import never changes | PROVED | `test_exhaustive_job_transitions`: each status against each event. For status only; counters may still be written |
| Every job ends | ARGUED | In memory: the pipeline ends in `_finish`. After a crash: a row untouched for 30 minutes is ended as failed when somebody reads it. A row nobody reads stays `running` |
| Only generated or edited import items take an edit | PROVED | `test_exhaustive_item_edit_table`: each status |
| Each photo is processed and saved once | TESTED | Queue claims compare the status, takeovers compare the start time. `test_any_interleaving_processes_and_saves_each_photo_once`, `test_two_servers_never_lose_or_repeat_an_item` |
| Photo numbers have no duplicates | ARGUED + TESTED | `social_import_photos_job_ordinal_unique` (012), `test_overlapping_pages_import_each_photo_once_and_in_order` |
| A running job is not evicted | TESTED | `test_a_live_job_is_never_evicted` |
| Web wizard, image and item states only move along their tables | PROVED | `batchExtractionMachine.test.ts` also tries each pair that is not in the table. For writes that go through the table |
| A late answer of the server never takes a photo or an edit from a batch item | TESTED | `useBatchExtraction.test.ts`, a property over sequences of answers |
| An ended import stays ended in the web app | TESTED | `useSocialImportQueue.machine.test.ts`, chosen pairs. While it is live, `resolveSocialImportStatus` takes whatever status the server sends, also outside the table; the table only limits the moves the page makes itself |
| The web try-on ignores events that do not fit its step | TESTED | `tryOnMachine.test.ts`, chosen pairs |
| Mobile job and photoshoot steps only move along their tables | PROVED | `photoshoot_machine_test.dart`, `extraction_jobs_provider_test.dart`, over all pairs |

## Storage

| Invariant | Status | Reason |
|---|---|---|
| A key belongs to one user | TESTED | `is_owned_storage_key` parses the key. `test_only_the_owner_owns_a_key` |
| Deleting a row takes only its own files | TESTED | `test_storage_delete_scope.py`: each combination of named and omitted kinds. Was a COUNTEREXAMPLE |
| A wardrobe item never loses its source photo | TESTED | `test_no_wardrobe_item_ever_loses_its_source`: any failed write, with review and cancel on one or two servers |
| Cleanup never takes a file in use | TESTED | A file stays while a known column contains its name in any form: key, old key, signed or encoded URL, article, JSON text. Was a COUNTEREXAMPLE: an import waiting for review for a day lost its images. `test_cleanup_never_takes_a_referenced_or_young_object` |
| Each column that can hold a key is known to the cleanup | PROVED | `test_every_column_that_can_hold_a_key_is_read_or_excluded` reads all migrations and asks about each text, array and JSON column, whatever its name |
| A file without a row is found and removed | COUNTEREXAMPLE | A crash between upload and insert leaves one. `storage_inventory.py --delete` removes it, but nothing runs it |
| Files of finished jobs are removed | COUNTEREXAMPLE | Photoshoot and extraction rows are never pruned, and a row protects its images. Owner decision: how long to keep them |

## Sessions and users

| Invariant | Status | Reason |
|---|---|---|
| A login never changes a client that others use | TESTED | Each auth call has its own client without a stored session. `test_interleaved_users_only_ever_send_their_own_token` |
| A rejected token ends the web session, an outage does not | TESTED | `authStore.tokens.test.ts`, property over any order of refresh, reload and logout |
| Only a refused session answers 401 | TESTED | `get_current_user` answers 503 when the database gives no answer. Was a COUNTEREXAMPLE: a failed profile read answered 401, and the web app and the admin console signed the person out. `test_profile_lookup_failure_does_not_trigger_auto_provisioning`, `test_auth_answering_user_not_found_is_a_refusal` |
| Two tabs do not use one refresh token twice | ARGUED | `navigator.locks` around the refresh, then a second look at the stored pair. A browser without locks falls back to that look only |
| An MCP code works once | ARGUED | `consume_mcp_oauth_authorization_code` (058) locks and marks it |
| A replayed MCP refresh token ends its family | ARGUED | `rotate_mcp_oauth_refresh_token` (058) holds the row lock until the new token is stored |
| An MCP refresh token works only for the client that got it | COUNTEREXAMPLE | Client B sends A's refresh token: the rotation does not look at `client_id` and answers with a token for A. B must already hold A's token, and these clients have no secret. A check could refuse clients that send no id: owner decision |
| Minted MCP tokens verify | TESTED | One issuer rule. `test_minted_tokens_verify_however_the_issuer_is_written` |
| Every query names the user | TESTED in part | The service role skips row policies. Routes are covered one by one; no test reads all queries |
| The backend decides on admin rights | PROVED | `test_non_admin_is_forbidden_on_every_admin_route` sweeps every admin route |
| Data of the last user is gone after sign-out | TESTED | Web stores, one by one and by a model of the request cache |

## Data shape

| Invariant | Status | Reason |
|---|---|---|
| A null in an update never breaks a later read | TESTED | Every update model, each field, on a database that refuses NULL where the migrations do: `test_a_null_never_reaches_a_column_that_refuses_it`. A new update model or NOT NULL column is noticed. Also `test_no_null_in_an_item_update_makes_a_response_the_model_forbids`, `test_no_null_in_an_outfit_update_breaks_the_reads`, `test_a_null_resets_one_field_to_its_default`. Rows that already hold a null are read as the default |
| One default body profile | TESTED | One lock per user, and an order of writes that never leaves none. A user who lost the flag gets it back: the linked profile, or else the newest, counts as default (`test_a_user_who_lost_the_default_flag_still_has_one_default`). A second worker process has its own lock |
| One connection per calendar provider | COUNTEREXAMPLE | No unique index. Two processes can insert two rows. Reads now take the oldest, so the user sees one |
| One primary image per item | COUNTEREXAMPLE | No index. `POST /items` with two images marked `is_primary` stores both marks. Later changes through `set_primary_item_image` (044) leave one |
| Every wear is counted | ARGUED for items, COUNTEREXAMPLE for outfits | Items: one statement (044). Outfits: read, then write, under a lock of one process; two workers can both store N+1 |
| A favourite tap turns the heart over | COUNTEREXAMPLE for items | `toggle_favorite` reads, then writes. Two fast taps both read "off" and both store "on". Outfits use `toggle_outfit_favorite` (044) |
| A shared outfit and its flag agree | ARGUED | One transaction, `upsert_shared_outfit` (045); one row per outfit, 011 |
| A retry with the same request id creates one item | ARGUED | `items_user_client_request_id_key` (047). Not for clients that send no id |
| Paging shows each row once | TESTED | Was a COUNTEREXAMPLE: items with equal wear counts could come twice. `test_paging_shows_every_row_once` covers items, outfits and events; `test_every_read_by_offset_sorts_by_a_unique_column_last` reads the source of every query that pages. Rows added or removed between two pages can still move others |
| A search finds the typed text | TESTED | Every search, `test_a_search_finds_the_names_that_contain_the_term`; `test_every_pattern_search_escapes_the_typed_text` covers a new one. The admin quota search was a COUNTEREXAMPLE: PostgREST could not read its filter. A typed `*` stands for any one character, because PostgREST has no escape for it |
| A text fits its column | PROVED | For the request models listed in `test_text_limits_match_columns.py`. Was a COUNTEREXAMPLE for calendar titles |
| A calendar time is one moment | COUNTEREXAMPLE | The column has no time zone: `10:00+05:30` is stored as 10:00. The web and mobile apps send UTC, other API callers may not |
| A day is the same day everywhere | TESTED | Python uses `utc_today`, SQL `CURRENT_DATE`. They agree while the database runs in UTC |

## Process

| Invariant | Status | Reason |
|---|---|---|
| One task at a time per key | TESTED | `KeyedLock`. Was a COUNTEREXAMPLE, trace: the registry is full; A holds the lock of key `b` and B waits; A leaves, the lock is free for a moment and is evicted; C asks for `b`, gets a new lock, and B and C are both inside. `test_one_key_admits_one_task_and_no_lock_is_left_behind` |
| One such lock is enough | COUNTEREXAMPLE | It ends at the process. During a deploy two processes run. The rows above that say "one process" depend on it |
| Every table write names its rows | PROVED | `test_every_table_write_has_a_row_filter` reads all source files |
| The server does not call its own network for a user | TESTED for imports, in part for Gemini | One rule for addresses, `is_public_address`, also for IPv4 inside IPv6. `test_remote_images.py`. Imports resolve a DNS name and connect to the address they checked. The Gemini download does not resolve names, so a name that points to an internal address passes |
| Client and server agree on the API | TESTED in part | The admin schema is checked in CI, and the API document is generated. Web and mobile types are written by hand |

## Open counterexamples, worst first

1. Two billing events for one user on two workers: the older one can win.
2. A webhook whose first worker dies after a duplicate was acknowledged is lost.
3. Quota of a job that dies with its process is lost for the day.
4. Outfit wear count, item favourite, calendar connection and default profile
   depend on one process.
5. Calendar times without a zone.
6. Primary image marks from `POST /items`.

1, 4 and 6 need a migration (a lock or an index), which this work was not allowed to add.
