# Bug ledger

Last updated: 2026-12-25

One row per class of bug this project has fixed, with the rule that prevents it
and the test that holds the rule. Add a row when a fix belongs to no class here;
add an incident to the row when it does.

Sources: all 62 commits up to 716ce6e, the RCA and sweep plans in
`docs/exec-plans/`, and the December 2026 untangle. The history before
2026-08-01 is squashed, so older bugs appear only where a plan names them.

**Kind** says how strong the test is:

- **P** property test: generated input, any order or any fault
- **E** every case of a finite set
- **X** chosen examples only
- **none** with the reason why

Python tests are named without a path; `backend/tests/properties/` holds those
that belong to no single service.

## Database and connections

| # | Class | First seen | Rule | Test | Kind |
|---|---|---|---|---|---|
| 1 | Dead pooled connection; every caller rebuilds the client at once | RCA 08-01 #3, 08-03, 08-05, 09-18 | Only a transport failure rebuilds. An error the database decided never does | `test_an_error_the_database_decided_never_rebuilds_the_connection`, `test_rebuild_inside_coalescing_window_reuses_the_current_client` | P, X |
| 2 | Write repeated after a lost answer | A1-07, daily refund | "Maybe applied" and "never sent" are different answers. Only "never sent" repeats a write that is not safe twice | `test_a_lost_answer_is_not_mistaken_for_a_request_that_was_never_sent`, `test_daily_quota_invariants.py` | P |
| 3 | Test double accepts what production refuses | `single()` 7edcb86, SQL NULL in `neq`, RPC scalar, Stripe objects, `order()` twice | A double is checked against the real client or SDK, not against the code | `test_unique_key_registry_mirrors_migrations`, `test_stripe_signed_webhook.py`, `test_auth_client_isolation.py` | E, X |
| 4 | Array literal sent to a JSON column | items-occasion RCA 08-07 | A list filter on a JSON column is JSON | `test_a_list_filter_on_a_json_column_is_json` | P |
| 5 | Reads stop at 1,000 rows | f8ecdd6 | A read that must be complete pages by id | `test_references_are_read_past_the_first_page`, `test_counts_are_right_past_the_row_cap` | X |
| 6 | Schema and code disagree; migration cannot run twice | batch-quota RCA, 08-07 #2, 049 | none: needs the hosted schema. `/ready` reports missing tables; CI reads the migrations | `scripts/check_migrations.py`, `test_ready_not_ready_when_schema_check_fails` | none |
| 7 | Pages repeat or skip rows | F1-09, twenty-bug #8, new | A paged list ends its sort with a unique column | `test_paging_shows_every_row_once`, `test_every_read_by_offset_sorts_by_a_unique_column_last` | P, E |
| 8 | Text longer than its column gives a 500 | B3-01, B3-03, B3-04, new (calendar) | A request model is never wider than its column | `test_a_text_longer_than_its_column_is_refused` | E |
| 9 | Several writes, no transaction | A2-04, 09-18 #4, F11 | Either one statement, or every prefix of the writes is a valid state | `test_a_crash_between_writes_never_leaves_zero_defaults`, `test_no_wardrobe_item_ever_loses_its_source` | P |

## Money and quota

| # | Class | First seen | Rule | Test | Kind |
|---|---|---|---|---|---|
| 10 | Quota charged or refunded twice; midnight; cancel | A1-07, A2-09, A3-11, 342299e | Reserve before work, return what never ran, once, on the day it was taken | `DailyQuotaMachine`, `test_any_sequence_keeps_terminal_final_and_row_converges`, `test_charge_equals_provider_calls_that_ran` | P |
| 11 | Late or repeated billing event overwrites a newer plan | A1-02 to A1-05, A1-09, F1 to F6 | One staleness rule on every rail; an event touches only the purchase it names | `test_subscription_event_ordering.py`, gift events in every permutation | P, E |
| 12 | Paid plan after its period ended | TD-031 | Paid needs a running period | `test_a_paid_plan_needs_a_running_period` | P |
| 13 | Webhook lost or acknowledged too early | F5, Apple `notificationUUID` | Acknowledge only a finished or a leased event; finish only your own lease | `test_iap_api.py` takeover case | X |

## Storage and images

| # | Class | First seen | Rule | Test | Kind |
|---|---|---|---|---|---|
| 14 | Expired or malformed image URL; wrong key | 08-08, 08-09, 08-31, a57478e, 63320ae | Every saved form leads to one key; URLs are minted on read | `test_every_saved_form_of_an_image_leads_back_to_its_key`, `test_a_minted_key_parses_back_to_its_owner_and_category`, `test_a_thumbnail_is_one_step_from_its_image` | P |
| 15 | Another user's file read or deleted | A2-01, A2-02 | One user id owns a key | `test_only_the_owner_owns_a_key`; images Worker: `worker.test.mjs` | P |
| 16 | Omitted scope means everything | new (item delete, vector search) | See [Scope audit](#scope-audit) | `test_storage_delete_scope.py`, `test_every_table_write_has_a_row_filter`, `test_find_similar_never_searches_the_items_of_everyone` | E |
| 17 | Cleanup deletes files still in use | new (temp cleanup) | Delete only what is old and whose file name is in no column, whatever the form of the reference; an unreadable table stops the run | `test_cleanup_never_takes_a_referenced_or_young_object`, `test_every_column_that_can_hold_a_key_is_read_or_excluded` | P, E |

## Users, sessions and access

| # | Class | First seen | Rule | Test | Kind |
|---|---|---|---|---|---|
| 18 | Query without the user | A3-02, A9-01, egress RCA, 043 | Service role skips row policies, so each query names the user | `test_migration_policy_scoping.py`; code review for queries | X |
| 19 | One user's session on a shared client | knot 2 | A login never touches a shared object | `test_interleaved_users_only_ever_send_their_own_token` | P |
| 20 | Stale answer or cache after logout, switch or change | F1-01 to F1-11, A9-04, 342299e, new (database outage answered 401) | Data carries its user and its generation; a late answer is dropped | web: `requestCache.test.ts` model, `authStore.tokens.test.ts`, `photoshootStore.runs.test.ts`, `useBatchExtraction.test.ts`, `test_missing_profile_provision_crash_is_an_outage_not_a_refusal` | P |
| 21 | Admin role and backend disagree | A8-01 to A8-03 | The backend decides; every admin route is swept | `test_non_admin_is_forbidden_on_every_admin_route`, `test_admin_reaches_every_admin_route` | E |
| 22 | Internal address fetched, path traversal | A3-04, A5-01, new (`127.1`, `127。0。0。1`, IPv4 inside IPv6) | One rule says which addresses are public. Read the host as the HTTP client does, on each hop | `test_no_spelling_of_an_internal_address_is_fetched`, `test_no_internal_ipv6_address_is_fetched`, `test_the_checked_address_is_the_one_connected_to_for_every_host_spelling`, `test_an_import_only_ever_connects_to_an_address_it_checked`, `test_an_accepted_redirect_stays_below_the_allowed_root`, `test_path_params_cannot_change_the_route` | P |
| 23 | Caller chooses its rate-limit identity or a sign-in target | B-04, OAuth popup | Trust only the hop our proxy added; compare whole hosts | `test_a_caller_cannot_choose_the_address_it_is_limited_by`, `test_sign_in_results_are_posted_to_our_own_pages_only` | P |
| 24 | Search text changes the filter | A2-19, A4-20, new (outfits, brand, `J.Crew`, `*` in a promo code) | Typed text is quoted and escaped, never cut, in searches, in the filter for several colours and in the check for a taken promo code. `*` has no escape: a search reads it as any one character, a promo code with one is refused | `test_a_search_term_cannot_add_a_filter_or_a_wildcard`, `test_a_quoted_value_reads_back_as_it_was_typed`, `test_a_star_never_finds_a_code`, `test_a_built_filter_is_one_filter_on_the_column_that_was_asked_for`, `test_a_search_finds_the_names_that_contain_the_term`, `test_every_pattern_search_escapes_the_typed_text`, `test_a_color_filter_looks_for_each_color_as_typed` | P |
| 25 | Private data in logs or error texts | 399599e | none general: any text can be private. The failure path logs the type only | photoshoot failure cases | X |

## Jobs and concurrency

| # | Class | First seen | Rule | Test | Kind |
|---|---|---|---|---|---|
| 26 | Finished job changes again; cancel loses a race | 2557daf, PR 27, new (a deleted item came back with its regenerated photo; an edit of a saved import item blocked Approve) | Terminal is final in memory and in the row | `test_exhaustive_transition_table`, `test_exhaustive_job_transitions`; web and mobile transition tables, "no order of job events, replays included, takes back what the user has" | E |
| 27 | Created twice on retry | F1-07, A9-06, 047 | The client names the request; the database keeps one | `test_create_item_race_collapses_onto_client_request_id_winner` and siblings; web batch save: `BatchExtractionFlow.save.test.tsx` | X, P |
| 28 | Memory grows with slow readers or old jobs | 512 MB plan, A5-08 | Each queue, history and registry is bounded; live work is never evicted | `test_sse_slow_consumer.py`, `test_a_live_job_is_never_evicted` | X |
| 29 | Lock dropped while in use | new (`KeyedLock`) | A lock lives as long as someone holds or awaits it | `test_one_key_admits_one_task_and_no_lock_is_left_behind` | P |
| 30 | Blocking call on the event loop; no time limit | 08-05 #7, 09-18 #2, knot 16 | Blocking work runs in a thread; each client has a timeout | `test_no_blocking_supabase_execute_in_async_code`, `test_user_routes_never_block_the_event_loop`, `test_no_bare_timeoutless_httpx_clients_in_app_code` | E |
| 31 | Failure shown as success | 08-05 zero images, 08-03 consumer crash, A10b-06 | Zero results is a failure; each ending sends its event | `test_pipeline_ends_with_one_matching_event_when_the_db_is_down` | X |

## Input, providers and units

| # | Class | First seen | Rule | Test | Kind |
|---|---|---|---|---|---|
| 32 | Provider error retried for ever, or not at all | 08-01 #5, 08-03 #8, 08-05 #4 | Retry only what can pass, a bounded number of times | `test_only_a_failure_that_can_pass_is_retried`, `test_a_permanent_failure_is_tried_once_and_attempts_are_bounded` | P |
| 33 | Model answer misread | 08-04 RCA, A3-06 | Any object in the prose is read whole; a box stays in the photo | `test_an_answer_wrapped_in_prose_is_read_whole`, `test_an_accepted_box_lies_inside_the_photo` | P |
| 34 | Date, time zone or unit | A4-02, A8-04, 672769e, F49, F50 | Units and spellings of a moment do not change the result; an end day is whole | `test_the_same_weather_is_dressed_for_the_same_in_both_units`, `test_a_calendar_bound_keeps_the_exact_moment`, `test_a_calendar_day_contains_its_whole_day`, `test_a_wrong_date_is_a_validation_error` | P |
| 35 | Duplicates in overlapping pages; gaps in order | 6d36974 | Drop duplicates, then number | `test_overlapping_pages_import_each_photo_once_and_in_order` | P |
| 36 | Client and server disagree on a name or type | A9-07, A10b-02, `redirectUrl` | none general. The API spec is generated and checked; the admin schema is checked in CI | `scripts/generate_api_spec_doc.py`, `npm run check:schema`, `test_reset_email_carries_the_redirect` | none |
| 41 | `null` in an update wipes data or breaks every later read | new (tags lost by each edit in the mobile app; "Set as default" of a body profile, which always failed; settings) | A null means what the installed clients mean by it. It is never stored where the response forbids it, and never sent to a column that refuses it | `test_a_mobile_item_edit_keeps_the_tags_and_clears_the_lists_it_shows`, `test_a_null_is_replaced_exactly_where_the_model_forbids_it`, `test_a_null_resets_one_field_to_its_default`, `test_a_row_that_already_holds_a_null_can_be_read`, `test_a_null_never_reaches_a_column_that_refuses_it` | E |

## Not testable as a property

| # | Class | First seen | Why | What holds it |
|---|---|---|---|---|
| 37 | Production setting missing | 08-01 #9, 08-05 #6 | The values live in the host | `test_config_health.py`, `/health` |
| 38 | Crawler rules and page routing | 0e28d36, f445139, abad7c3, 3145873 | Behaviour of the edge host | `seo-build.test.mjs`, with a property for the blog mirrors that a build writes and reads back |
| 39 | Content policy, fonts, SDK pins, native builds | b6e0444, 262c8fb, 2557daf | Decided by a browser or a store | build and release checklist |
| 40 | Layout and look | mobile sweeps 08-09, 08-31 | Judged by eye | golden and screenshot review |

## Proof that the properties work

A backend property is listed only after it failed with the original bug put back. 35
such mutations were run on 2026-12-24, and each made its test fail:

| Area | Bugs put back |
|---|---|
| Keys | bucket name kept, HEIC and BMP unknown, prefix check for owner, thumbnail of a thumbnail |
| Boundaries | first forwarded hop trusted, host suffix without a dot, dot segments in a redirect, search syntax, wildcard, raw predicate, array literal |
| Dates | bound without its zone, end of day at midnight, invalid date accepted |
| Providers | Celsius read as Fahrenheit, braces in strings, box not clamped, daily quota retried, `should_retry` ignored, database error read by its text, lost answer taken for "never sent" |
| Lists | no tie-break in items, outfits, calendar; outfit wildcard; numbers before duplicates are dropped |
| Downloads | loopback only, first hop only, address not pinned, internal address accepted by the import |
| Other | paid plan after its end, lock evicted, table delete without a filter, unlimited title, vector search without a user |

Two properties missed their bug at first and were corrected: the redirect test
did not resolve dot segments, and the predicate test rejected a legal column.

`backend/tests/properties/` takes about 10 s of processor time. Each new test was also run once with 2,500
examples.

## Scope audit

Every backend function was checked where `None`, an empty value or an omitted
argument could mean "all".

| Function | Omitted scope | Verdict |
|---|---|---|
| every `.table().update()` and `.delete()` | whole table | Safe: each has a row filter, and a static test keeps it so. `cleanup_expired_sessions` filters by expiry only, on purpose |
| `StorageService.resolve_owned_storage_paths` | all files of the user | Was a **counterexample**, fixed. Only account deletion names no kind |
| `admin_service.storage_temp_cleanup`, `cleanup_temp_assets.py`, `storage_inventory.py --delete` | all old temporary files | Were **counterexamples**: files that rows still used were deleted. Fixed: one rule in `storage_cleanup.py` |
| `VectorService.find_similar` | items of every user | Every caller passed the user. The argument is now required |
| SQL `release_ai_usage(p_count)` (024), `release_daily_photoshoot_usage` (029) | `NULL` passes `p_count <= 0` and empties the counter | **Open, not reachable**: Python always sends a whole number. Needs a migration |
| `SocialImportJobStore.update_job` without `exclude_statuses` | a finished job too | Safe: those calls write counters and metadata, not a status |
| `materialize_image_urls(owner_user_id=None)` | no key is derived from a stored URL | Safe: the anonymous share page only |
| `delete_multiple_images([])`, `delete_temp_objects([])`, `batch_delete([])`, `delete_user_items("")` | nothing | Safe |
| cache clears without a key | whole cache | Safe: a cache refills |
| admin bulk actions | | There are none |
| scripts for all users | every free user | **Open**: see below |

These scripts change production data on a bare run, because `DRY_RUN` is off by
default: `grant_free_pro_month`, `upgrade_free_users_to_pro`,
`repair_pending_referrals`, `revert_expired_pro_trials`,
`convert_account_to_free`, `backfill_transparent_backgrounds`,
`create_promo_code`. The storage scripts default to a dry run. Making all of
them safe by default is an owner decision, because existing runbooks rely on it.
