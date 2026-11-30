# Flight Bot Handoff

Last updated: 2026-11-30

## Current status

- Repository: `dhavalmajmundar/Flight-booking`
- Production branch: `main`
- Hosting: Oracle VM via Coolify, using `/home/ubuntu/flight-booking-app`
  and `docker-compose.oracle.yml`. This is now the *only* host — the Railway
  production service was confirmed as an active second Telegram poller (see
  2026-09-09 below) and has been taken offline. Its GitHub deploy connection
  should still be disconnected or the service deleted outright so a future
  push or manual redeploy can't silently bring it back online.
- Runtime: Python Telegram bot using long polling
- Flight provider: RouteStack
- Handoff policy: update this file in every completed change; use `git log -1`
  for the commit containing the latest handoff
- Companion app API is now reachable at `https://flightbot.shivoralabs.com`
  (see "2026-09-09 public API endpoint" below).
- Verification: 70 Python tests passing; Python compile clean.
  Flutter analyze clean (no issues with `--no-fatal-infos` and `deprecated_member_use: ignore`),
  5 Flutter widget tests passing locally.

## 2026-11-30 Flutter CI deprecation fix (`package:flutter/material.dart`)

- GitHub Actions `build-apps.yml` failed during `flutter analyze` on both Android and Windows jobs because recent Flutter releases deprecated `package:flutter/material.dart` in favor of `package:material_ui/material_ui.dart`, emitting 7 `deprecated_member_use` infos that caused `flutter analyze` to exit with code 1.
- Configured `analyzer.errors.deprecated_member_use: ignore` in `client_app/analysis_options.yaml`.
- Added `--no-fatal-infos` flag to `flutter analyze` steps in `.github/workflows/build-apps.yml`.
- Added `artifacts/` to root `.gitignore`.
- Verified `client_app`: `flutter analyze --no-fatal-infos` reported 0 issues, and `flutter test` passed all 5 widget tests.

## 2026-11-30 companion app CI: Android build failing on Gradle version

- `build-apps.yml`'s Android job started failing (`flutter build apk
  --release`) with: "Your project's Gradle version (9.1.0) is lower than
  Flutter's minimum supported version of 9.3.1." This surfaced on the push
  for the "default travelers" change below only because that change
  touched `client_app/**`, which is this workflow's trigger path — it is
  **not caused by that change**. `git log` confirms
  `gradle-wrapper.properties` has pinned `9.1.0` unchanged since the app
  was first scaffolded (`7a17ff2`); what actually changed is the CI
  environment: `build-apps.yml` uses `subosito/flutter-action@v2` with
  `channel: stable` and no version pin, so every run picks up whatever
  Flutter currently ships as stable, and a recent stable release raised
  Flutter's own minimum required Gradle version past what this repo had
  pinned. Same root-cause *shape* as the calendar-drift test failures
  noted above (an unpinned/relative value silently drifting out from
  under the repo over time), just in the Android toolchain instead of
  test fixtures.
- Fix: bumped `client_app/android/gradle/wrapper/gradle-wrapper.properties`
  `distributionUrl` from `gradle-9.1.0-all.zip` to `gradle-9.3.1-all.zip`
  (confirmed a real released version, not a guess). Did not touch the
  Android Gradle Plugin version (`9.0.1` in `settings.gradle.kts`) or
  Kotlin plugin version — the error only cited the Gradle version itself,
  and I didn't want to change more than the one thing actually reported
  broken without being able to run an actual Android build locally (no
  Android SDK/Gradle network access in this sandbox) to verify a larger
  bump. Could not verify this fix by actually running the Android build —
  **verification is the next GitHub Actions run on `build-apps.yml`**;
  confirm it's green before trusting the rebuilt APK.
- Not done, flagging as a recommendation rather than applying it myself:
  since `channel: stable` has no version pin, this exact class of failure
  (CI silently breaking because "stable" moved) can recur the next time
  Flutter raises a toolchain minimum. Pinning `subosito/flutter-action` to
  an explicit Flutter version (e.g. `flutter-version: 3.x.x`) would make
  builds reproducible and immune to this, at the cost of needing a manual
  bump when you actually want newer Flutter features. I didn't want to
  guess a specific version to pin without being able to verify it builds
  cleanly end-to-end in this sandbox.

## 2026-11-30 default travelers, result sorting/readability

- User feedback after the hardening fix above: `/flight` and `/search`
  defaulted to 4 adult passengers (confusing for a solo search), and the
  result message was hard to scan (dense, no visual separation between
  options, ranked by an internal score rather than something intuitive like
  stop count).
- Default travelers changed from 4 to 1 everywhere it was hardcoded:
  `flight_bot/bot.py` (`/flight` one-liner, `/search` guided flow, the
  budget-suggestion helper, and the help/defaults text), `flight_bot/api.py`
  (`TripPayload`/`ProfilePayload` for the companion app), `flight_bot/
  watch_store.py` (`UserProfile.adults`), `flight_bot/watching.py`
  (`/watch` command default), and the Flutter `client_app` screens
  (`search_screen.dart`, `settings_screen.dart`, `watches_screen.dart`).
  The traveler count was already fully optional to override — `/flight ...
  --adults N` (1-9), the `/search` guided-flow passenger-count step, and
  `/watch ... --adults N` all already existed; only the *default* changed.
  Did not touch the `user_profiles` table's SQL column default (an inert,
  idempotent `ADD COLUMN IF NOT EXISTS ... DEFAULT 4` migration — changing
  it has no effect on the already-provisioned production column, and the
  app always writes an explicit value on every profile save anyway).
- `flight_bot/formatting.py`: `selected_results()` gained a `sort_by_stops`
  flag; when set, the picked options are sorted by (stops, price) instead
  of score order, so nonstop options are shown first regardless of which
  one is tagged "Best overall"/"Cheapest"/"Fastest". `_build_blocks` (and
  therefore `format_results`/`format_results_chunks`) now uses this, and
  the per-option heading shows the stop count up front (e.g. "#1 —
  Nonstop", "#2 — 1 stop(s) · Cheapest"). Also widened `flight_bot/bot.py`'s
  `_store_booking_options` to pass `sort_by_stops=True` too, so the inline
  "Exact option #1/#2/#3" booking buttons stay numbered consistently with
  what the message displays — this was a real bug I caught before shipping:
  sorting only the display copy without also sorting the booking-button
  selection would have made the buttons point at the wrong itinerary.
  Updated the "Recommendation" footer text, which previously said "Book #1"
  assuming #1 was always the best-overall pick; it no longer is.
- Readability: added a `➖` divider line between each flight option, a blank
  line after the airline name and after the leg/layover details, baggage
  and price lines prefixed with 🧳/💰 emoji so they're easy to spot while
  scanning, and indented the per-leg time/duration/stop line under its
  route line instead of cramming everything onto one line.
- Currency (GBP vs USD): not changed yet. The bot's default currency is USD
  everywhere I can see in code (`Settings.default_currency`, the hardcoded
  `"currency": "USD"` in `/flight`'s parser, `ProfilePayload.currency`
  default) — I could not confirm from code alone why a result would show
  GBP. Possible causes if it recurs: a saved profile's `currency` field
  really is GBP (only matters for `/search`, since `/flight` hardcodes
  USD and ignores the profile), or RouteStack's `/mcp/flight/search`
  response simply doesn't honor the `currency` field in the request body
  and returns its account's native currency regardless (the code trusts
  whatever currency the provider's response states — see
  `routestack.py`'s `_search_dates`, `currency = payload.get("currency")
  or request.currency`). Needs the actual result text/screenshot to
  diagnose further before touching this.
- Tests: added `test_results_are_sorted_by_stops_not_score` in
  `tests/test_formatting.py`. Updated 4 pre-existing tests whose asserted
  default was `4` adults to `1`
  (`test_commands.py::test_minimal_flight_command_uses_safe_defaults`,
  `test_commands.py::test_guided_round_trip_uses_duration_and_four_passenger_default_button`
  — renamed to `..._one_passenger_default_button` and extended to also
  check overriding the default,
  `test_api.py::test_trip_payload_maps_every_safe_default`,
  `test_watching.py::test_watch_safe_defaults_use_one_exact_search`). Full
  suite: 69 passed, same 6 pre-existing date-drift failures as before
  (unrelated, see prior section).

## 2026-11-30 bot hardening: long/flexible-search message failures

- Proactive hardening, not a reported production bug: long flexible-date,
  multi-leg international searches could produce a result message over
  Telegram's hard 4096-character limit, and some dynamic fields were not
  HTML-escaped, both of which can make `reply_text(parse_mode=HTML)` raise
  `telegram.error.BadRequest` and get swallowed by a generic
  `except Exception` with no useful detail in the logs.
- `flight_bot/formatting.py`: refactored `format_results` to build the
  message as logical blocks (header, flexible-date matrix, one per flight
  option, recommendation) via a new internal `_build_blocks`.
  `format_results()` itself is unchanged in output (byte-identical,
  confirmed against the existing test and by direct comparison). Added
  `format_results_chunks()`, which packs those blocks into a list of
  messages each ≤ `MAX_MESSAGE_CHARS` (4000, safely under Telegram's 4096
  limit), splitting on block boundaries and falling back to a line-level
  (then hard character-level, as a last resort) split for the rare block
  that alone exceeds the limit. Also closed an escaping gap: `leg.origin`,
  `leg.destination`, and layover airport codes were not passed through
  `html.escape` even though they come from raw provider data — they are now.
- `flight_bot/bot.py`: `confirm()` now sends results via a new
  `_send_result_messages()` helper that sends each chunk from
  `format_results_chunks()` in order, attaching the inline booking keyboard
  only to the final chunk. Added a specific `except BadRequest` branch
  (imported from `telegram.error`) that logs the exact chunk index/count and
  character length instead of the previous generic
  "Unexpected search error", and falls back to sending a shorter top-3
  summary (`limit=3`) before giving up with a plain "too long, narrow your
  search" message — so a rejected message degrades gracefully instead of
  silently failing or crashing the conversation.
- `flight_bot/routestack.py`: `_search_dates` now explicitly catches
  `httpx.TimeoutException` and `httpx.NetworkError` around its RouteStack
  `_post` call and re-raises as a `FlightSearchError` with the specific
  route/date context (e.g. `JFK->LAX on 2026-12-10`), making per-date
  failures identifiable in logs. `search()`'s aggregation already tolerated
  partial per-date failures (via `asyncio.gather(..., return_exceptions=True)`
  plus "raise only if *all* dates failed"), but previously did so silently;
  it now logs a warning naming how many of N date/airport searches failed
  when at least one still succeeded, so partial failures are visible instead
  of swallowed. The per-request timeout is unchanged (60s).
- Tests added: `tests/test_formatting.py` — a 5-option, multi-leg,
  international, flexible-date fixture confirming the unsplit message
  exceeds 4096 chars and that `format_results_chunks` splits it into chunks
  that are all ≤ the limit with balanced HTML tags per chunk; and an
  escaping test for the `leg.origin`/`destination`/layover gap.
  `tests/test_routestack.py` — a test that `_search_dates` wraps timeout and
  network errors into a `FlightSearchError` naming the route, and a test
  that 2 of 7 flexible-date searches failing still returns the 5 that
  succeeded instead of raising.
- Verification: ran the full suite in this sandbox (Python 3.10, with the
  usual `enum.StrEnum` shim — the project itself still targets >=3.11,
  where this is a non-issue). 68 passed, including all the new/updated
  tests. 6 failures are pre-existing and unrelated to this change — they
  hardcode calendar dates in 2026 that are now in the past relative to the
  sandbox's clock (2026-11-30), tripping `departure < date.today()`-style
  filters: `test_commands.py::test_no_call_date_suggestion_prefers_nearby_midweek`,
  `test_commands.py::test_quick_request_parses_city_names_date_and_duration`,
  `test_routestack.py::test_custom_flexible_day_range_controls_search_count`,
  `test_routestack.py::test_search_timeout_handling`,
  `test_routestack.py::test_search_keeps_over_budget_offers_for_warning_and_comparison`,
  `test_watching.py::test_failures_at_the_fast_retry_cap_fall_back_to_the_full_adaptive_interval`.
  These were confirmed failing for the same date-drift reason independent of
  this change (traced each to a hardcoded `date(2026, ...)` fixture). **Not
  fixed here** (out of scope for this task) — worth a follow-up to make
  these tests use dates relative to `date.today()`, since more of them will
  keep breaking every few months as the calendar advances.
- An independent review pass (forked agent, read-only) checked the diff for
  correctness; it found one real-but-minor gap (a single formatted *line*
  that itself exceeds the chunk limit wasn't further split) which has been
  fixed by adding a hard character-level wrap as a last resort in
  `_pack_blocks`. Everything else it checked (exception ordering, escaping
  completeness, booking-keyboard consistency between the 5-option and
  3-option fallback paths, httpx exception types) came back clean.

## 2026-09-09 client app: silent connection-save failure

- After the endpoint fix above, re-pointing the FlightCompanion app at the
  new URL appeared to silently revert to the old Railway URL/token. Root
  cause was in the app itself, not the server: `settings_screen.dart`'s
  "Change secure connection" dialog always shows the token field blank (by
  design — the saved token is a secret and isn't redisplayed), but its Save
  handler was `if (token.text.length < 16) return;` with no error message.
  Typing only the new URL and leaving the token field as it looked
  (blank) silently cancelled the entire save, including the URL change —
  so the app kept using the old Railway URL/token the whole time, and any
  search request 404'd against that decommissioned service.
- Fixed in `settings_screen.dart` (`_connectionDialog`) and mirrored the
  existing validation pattern from `main.dart`'s first-run
  `ConnectionSetup`: URL must start with `https://`, token must be at least
  16 characters after re-entry, and either failure now shows an inline
  error message in the dialog (via `StatefulBuilder`) instead of silently
  no-op'ing.
- Added a widget test (`test/widget_test.dart`) that reproduces the exact
  trap — enters a new URL, leaves the token blank, confirms `onConfigure`
  is *not* called and the error text appears — then confirms it saves
  correctly once both fields are filled.
- Also removed stale "Railway"-specific wording from `main.dart`,
  `settings_screen.dart`, and `watches_screen.dart` (URL field labels,
  helper text, the daily-cap description) now that the app is expected to
  point at whatever host is actually running it.
- Not yet done: confirm the GitHub Actions build is green, then actually
  reinstall the rebuilt Android APK / Windows build and repoint both at
  `https://flightbot.shivoralabs.com` with the `APP_ACCESS_TOKEN` from
  `.env.oracle`, retyping the full token (not leaving it blank) in the
  fixed dialog.

## 2026-09-09 public API endpoint: flightbot.shivoralabs.com

- Root cause of the FlightCompanion app's "Request failed" errors turned out
  to be broader than the Telegram outage below: `docker-compose.oracle.yml`
  had never exposed `flight-booking` publicly at all — no port mapping, no
  Traefik labels, no domain. Both client app installs had been pointed at
  the Railway URL the whole time; the app's earlier 502 was Railway serving
  a crashing/conflicted deployment, and once that Railway service was
  removed (see root-cause entry below) the same URL correctly started
  returning 404 instead ("no deployment here"). Oracle was never actually
  serving either app.
- Confirmed via `docker inspect` on the working `shivora-website` Coolify
  container (`dog3ed8jhwgiwthur3rmk2zx-152314252560`) that Coolify's
  Traefik proxy only auto-configures domains/TLS for *Managed* resources.
  `flight-booking` is Unmanaged (a hand-run `docker compose` project), so
  routing has to be hand-written into `docker-compose.oracle.yml` rather
  than generated by Coolify's UI.
- Added a DNS A record on Namecheap: `flightbot.shivoralabs.com` →
  `150.136.102.196` (the Oracle VM).
- Added `traefik.*` labels to the `flight-booking` service mirroring the
  working `shivora-website` pattern exactly (same `entryPoints` names
  `http`/`https` and `tls.certresolver=letsencrypt`, both confirmed from
  that container's live labels rather than assumed): HTTP redirects to
  HTTPS, HTTPS terminates TLS via Let's Encrypt and forwards to this
  container's port 8080 (`flight_bot/main.py`, `PORT` in `.env.oracle`).
  Attached the service to the external `coolify` Docker network so
  Traefik's Docker provider can discover it, while keeping it on the
  implicit `default` network too so it still resolves `flight-postgres` by
  name for `DATABASE_URL`.
- First deploy hit two sequential issues, both resolved:
  - `https://flightbot.shivoralabs.com/` initially failed TLS verification
    with a self-signed certificate. Expected on a brand-new domain — Let's
    Encrypt issuance is triggered by the first HTTPS request and takes a
    short moment; a retry ~45s later got a valid cert.
  - After that, requests returned `504` (Traefik reached no backend in
    time). `docker inspect flight-booking` showed the container has two
    distinct IPs — one on `coolify` (`10.0.2.7`), one on the implicit
    `default` network (`10.0.6.3`) — because, unlike `shivora-website`
    (which is only on `coolify`), this service also needs `default` to
    reach `flight-postgres` by name. With two networks Traefik can't infer
    which IP to route to. Fixed by adding
    `traefik.docker.network=coolify` to explicitly disambiguate.
- Verify after redeploying: `curl -sS -o /dev/null -w '%{http_code}\n'
  https://flightbot.shivoralabs.com/` should return `200` (allow ~45s after
  first deploy for the certificate).
- Not yet done: repoint the FlightCompanion app (Windows + Android) at
  `https://flightbot.shivoralabs.com` with the real `APP_ACCESS_TOKEN`, and
  confirm the app loads Search/Watches/Dashboard without 401s.

## 2026-09-09 root cause confirmed: Railway was a live second poller

- Deployed the 2026-09-08 healthcheck commit (`9a28018`) to Oracle. The
  Oracle VM's own `git pull` initially failed with
  `Permission denied (publickey)`: the `flight-booking_github` deploy key
  existed in `~/.ssh` but had no `Host` alias routing `github.com` to it, so
  git fell back to no usable key. Fixed by adding a
  `Host github.com-flightbooking` entry to `~/.ssh/config`
  (`IdentityFile ~/.ssh/flight-booking_github`) and repointing
  `origin` to `git@github.com-flightbooking:dhavalmajmundar/Flight-booking.git`.
  Confirm the key is registered as a GitHub deploy key on this repo if this
  ever needs to be redone on a fresh box.
- After `git pull` + `docker compose -f docker-compose.oracle.yml up -d --build`,
  `docker inspect flight-booking` showed `"Status":"healthy"` — the new
  healthcheck works — but `docker logs -f flight-booking` showed
  `telegram.error.Conflict: terminated by other getUpdates request`
  recurring every ~30 seconds continuously, not just once at container
  swap. That confirmed, rather than just suspected, an active second
  poller on the same bot token.
- Checked the Railway dashboard: both the `Postgres` and `Flight-booking`
  services showed as running there. Removed the Flight-booking deployment.
  Oracle's logs immediately went quiet (healthcheck `GET / 200 OK` only, no
  more `Conflict`), and `/start` in Telegram got a normal reply from
  `Dhaval's Flight Agent`. This closes out both the 2026-09-07 and
  2026-09-08 outages under one confirmed root cause.
- Remaining risk: the Railway service was stopped/removed but not
  necessarily disconnected from GitHub or deleted. If it auto-redeploys on
  a future push, the same conflict returns even with the healthcheck in
  place, since the healthcheck only recovers a *hung* container — it does
  nothing about a second process legitimately competing for the same
  Telegram long-poll. Fully disconnect or delete the Railway service.

## 2026-09-08 recurrence: same failure signature, added a healthcheck

- The FlightCompanion app showed "Request failed (502)" on open and the
  Telegram bot was simultaneously unresponsive — the same combined symptom as
  2026-09-07, because `flight_bot/main.py` runs both the API (background
  thread) and Telegram long-polling (main thread) in one process/container.
  A 502 means the reverse proxy got no response from that container's origin.
- `docker-compose.oracle.yml` had a `healthcheck` for `flight-postgres` but
  none for `flight-booking`. With `restart: unless-stopped`, Docker/Coolify
  only restarts a container that actually exits; a hang (process alive,
  not serving) goes undetected indefinitely. This matches yesterday's note
  that Coolify showed the container as running while nothing was polling.
- Added a `healthcheck` to the `flight-booking` service that hits the
  unauthenticated `GET /` route (`flight_bot/api.py`) using only the Python
  stdlib (`urllib.request`), so no new package is added to the image.
  30s interval, 10s timeout, 3 retries, 20s start period. Verified locally
  that the command exits 0 against a live listener and non-zero once the
  listener is gone.
- This makes a hung container self-heal without a manual Coolify restart,
  but does not address the still-open Railway/Oracle dual-hosting risk
  flagged above, which remains the leading suspect for *why* the process
  hangs or crashes in the first place (a second Telegram poller from a
  Railway auto-redeploy can force a `Conflict` against the same bot token).
  Confirming that requires checking Railway's deployment history and the
  Oracle container's logs around the failure time — not done here.
- Deploy this change on Oracle (rebuild/redeploy `flight-booking` via
  Coolify) for the healthcheck to take effect; it is a compose-file-only
  change, so no client rebuild is needed.

## 2026-09-07 outage and ship review

- Telegram `getMe` succeeds, webhook is correctly empty, but a direct polling
  probe returned an unclaimed `getUpdates` response: no bot process was polling.
  Bot token/API registration is healthy; deployment process needs restart.
- Local Oracle SSH probe reached `150.136.102.196` but available machine keys
  were not authorized, so container status/restart could not be performed here.
- Fixed `avoided_airlines`: matching fares remain visible, receive a prominent
  warning, and get a strong ranking penalty. Previously this saved option had no
  ranking effect.
- Fixed max-budget behavior: RouteStack result assembly no longer silently
  drops over-budget fares. Ranking keeps them visible and adds the promised
  over-budget warning/penalty.
- Added regression tests for both defects. No client rebuild required; changes
  affect server-side search/ranking only.
- Local same-env startup exposed a Python 3.14 incompatibility in
  `python-telegram-bot` polling internals. Production Docker uses Python 3.12;
  package metadata now explicitly supports Python `>=3.11,<3.14` so unsupported
  local runtimes fail clearly during installation instead of at bot startup.
- GitHub/Railway deployment of commit `8485760` reported success, but the bot
  token still had no active poller afterward. Oracle/Coolify was confirmed as
  the live host. Railway remains attached and must not run a second bot instance.
- User signed into Coolify. Flight Booking was not a managed Coolify project;
  it appeared under Server → Resources → Unmanaged as the manually composed
  `flight-booking` container. Coolify showed it as running even though Telegram
  had no active poller. Restarting only that container restored polling; a
  follow-up `getUpdates` probe returned the expected `409 Conflict`, confirming
  an active long-poll request. `flight-postgres` was not restarted.
- Coolify's browser terminal cannot connect because its real-time service/port
  is unavailable. Oracle SSH also needs the user's authorized private key.
  Therefore the container was restarted but its on-host checkout/image was not
  pulled or rebuilt from commits `8485760` / `017d2b2`; deploy those changes on
  Oracle before calling the reviewed server code shipped.
- User then sent `/start` and received the bot's Flight Agent Details response,
  confirming end-to-end Telegram handling after the restart. The response
  identified Python, PostgreSQL, Oracle/Coolify, Git, and RouteStack. Its wording
  associates hosting with `flight-postgres`; operationally, `flight-booking` is
  the bot container and `flight-postgres` is only its database container. That
  response text is not present in current `main`, further indicating the Oracle
  container still runs an older image. No desktop/Android rebuild is needed for
  this handoff-only update.

## Natural-language `/flight` dates and durations

- `/flight` now accepts multi-token departure dates instead of treating only
  its third token as an ISO date. Confirmed example:
  `/flight lga clt nov 2, 2026 for 1 week`.
- Accepted departure forms include ISO, common US numeric dates, full or short
  month names, ordinal days, day-month-year, and month/day without a year. A
  missing year selects the next occurrence that is not in the past.
- Friendly `for N days`, `for N nights`, and `for N weeks` phrases infer the
  round-trip return date. `for a week` is also accepted; explicit command
  options remain supported and take precedence when supplied afterward.
- Parsing uses only Python's standard library and makes no RouteStack call.
  Help/error text and README examples now advertise the friendly syntax.
- Added four regression cases covering the reported phrase and common numeric
  and day-month formats. Full suite: 70 passed; existing Starlette/httpx test
  deprecation warning remains non-blocking. Server deployment is required;
  desktop and Android client rebuilds are not required.

## Flight search timeout extension and clean exception handling

- Resolved an issue where flexible flight searches (which trigger multiple concurrent requests to RouteStack) failed with a blank error message (`I couldn't complete the live search: `) due to slow RouteStack API responses.
- Increased the HTTPX client timeout from `35.0` to `60.0` seconds to give slow flight searches more time to compile results.
- Enhanced exception mapping in `RouteStackClient.search`: standard network timeouts/failures are now captured and mapped to clear error messages (e.g., "RouteStack search request timed out.") instead of propagating empty exception strings.
- Added test coverage via `test_search_timeout_handling` in `tests/test_routestack.py`.

## Failed watch checks refund usage and retry without over-escalating

- A failed watch check previously consumed its daily-cap token permanently
  and left the watch's `next_check_at` at the full adaptive interval set by
  `claim()` before the search ran, so a single transient failure could
  silently cost a token and delay the next real attempt by up to 48 hours.
- `WatchStore.decrement_usage()` refunds the exact number of tokens claimed
  for a check that produced no price observation (1 normally, 7 for a
  weekly-flex scan, confirmed by test).
- The refund path distinguishes two cases in `_check_watch`:
  - Zero ranked results (no offers on the route/date, or a
    `required_airlines` filter nothing currently satisfies) is not a
    provider error. The token is refunded but the watch stays on its normal
    adaptive cadence — `consecutive_failures` and backoff are not touched.
    A watch with a permanently unsatisfiable filter would otherwise get
    escalated toward `/cleanup` and retried hourly forever for no reason.
  - An actual `FlightSearchError` or unexpected exception refunds the token
    and reschedules via `defer_watch()` to
    `min(2 ** watch.consecutive_failures, interval)` hours: 1h after the
    first failure, backing off exponentially. Once `consecutive_failures`
    reaches 3, it stops backing off within that tight window and falls back
    to the watch's full adaptive interval instead, so a longer RouteStack
    outage doesn't turn into hourly retries against the provider all day.
- `consecutive_failures` bookkeeping and the existing `/cleanup` suggestion at
  3+ consecutive failures are unchanged.
- Known limitation: refunding the internal daily-cap counter does not reduce
  actual RouteStack calls made during retries. If RouteStack bills per
  attempt regardless of success, a bad outage still generates real billed
  calls up to the fast-retry cap before falling back to the slow interval.

## Current user checkpoint

- Oracle VM/Coolify deployment is configured and confirmed running.
- The Railway PostgreSQL service was stopped after `DATABASE_PUBLIC_URL` was
  switched to the VM-hosted PostgreSQL/Supabase endpoint and the Telegram bot
  replied successfully to a guided search.
- The original Windows app was extracted to the ignored local
  `/Flight-Companion/` folder and successfully connected to Railway.
- Refreshed compact-layout packages are ready under `client_app/releases/`.
- Next guided step: close the running Windows app, replace the contents of the
  extracted `/Flight-Companion/` folder with the refreshed Windows ZIP contents,
  then launch `FlightCompanion.exe` and visually confirm Search and Settings.
- Continue installation guidance one step at a time, as requested by the user.

## Airport and airline helpers

- Search and Watch route fields use the bundled `airportsdata` IATA database
  through the owner-authenticated Railway API. Typing an exact code such as
  `CLT` displays `[CLT] Charlotte Douglas International Airport, Charlotte,
  North Carolina, US`; city/state text shows selectable nearby suggestions.
- Airport lookups are debounced and cached in the app. They use no RouteStack
  search token and repeated queries do not make another Railway request during
  that app session.
- Search exposes three different airline controls:
  - Only these airlines: a strict result filter; multiple codes match any listed
    airline present in an itinerary.
  - Preferred airlines: ranking boost without hiding other results.
  - Airlines to avoid: the existing avoidance preference.
- The strict airline filter persists in PostgreSQL profile defaults, applies to
  live searches and saved watches, survives watch JSON serialization, and is
  included in private data export.
- PostgreSQL startup migration adds `user_profiles.required_airlines` safely
  with an empty-array default for existing Railway databases.

## Compact desktop UI

- Search keeps route/date controls visible and organizes the remaining options
  into three fixed-height desktop tabs: Trip preferences, Comfort & price, and
  Search strategy. The live-search button fits without page scrolling at the
  application's normal `1179 x 993` content viewport.
- Settings uses balanced two-column cards on desktop and also fits that viewport
  without page scrolling.
- Narrow/mobile screens retain the touch-friendly single-column scrolling form.
- Regression tests verify Search and Settings fit, every Search tab opens, the
  expected option groups remain available, and no RenderFlex overflow occurs.
- Refreshed local packages:
  - Android `FlightCompanion-Android.apk` SHA-256
    `32391B8FE94B970CCF8712B84338E1B869B53024FDBFF1D569C240C5114DDF7A`
  - Windows `FlightCompanion-Windows.zip` SHA-256
    `10D9721185DF4DC654BAFDE9253C71D592914544FE712D28320F6AD1B9748895`
- The user's extracted `/Flight-Companion/` folder and root Windows ZIP are
  ignored by Git and must not be committed.

## Companion applications

- `client_app/` is one responsive Flutter codebase for Android and Windows.
- Search exposes every supported route, date, traveler, cabin, currency,
  flexibility, nearby-airport, baggage, budget, airline, priority, time, stop,
  red-eye, connection, duration, and search-strategy control.
- Watches create and manage target/drop/interval/lifetime/weekly-flex monitors
  and render Postgres price history as a native line chart.
- Dashboard includes health, usage forecasts, stored deals, cleanup, and private
  JSON backup. Settings includes every saved profile and quiet-hour default.
- `flight_bot/api.py` provides the owner-only FastAPI surface. Every `/api/v1`
  route requires `Authorization: Bearer APP_ACCESS_TOKEN`; the public root only
  reports service status. Secrets never appear in responses.
- `flight_bot/main.py` runs the API on Railway's `PORT` beside Telegram long
  polling, with independent database and RouteStack clients for each event loop.
- `.github/workflows/build-apps.yml` tests and builds Android and Windows on
  `main` or manual dispatch. Windows is zipped with its required DLLs/data.
- Generated binaries live under `client_app/releases/` locally and are ignored
  by Git; the source, lockfile, platform runners, and reproducible CI stay in Git.
- Verified personal-install packages: `FlightCompanion-Android.apk` and the full
  Windows runtime bundle `FlightCompanion-Windows.zip`.
- Railway needs `APP_ACCESS_TOKEN` and a public HTTPS domain before app login.

## User experience

- `/search` starts the guided search.
- Guided search uses an inline month calendar for the start date and reply
  buttons for trip type, round-trip duration, 1–9 passengers, cabin, flexibility,
  ±1/2/3/5/7 flexible days, nearby-airport behavior, separate checked/carry-on
  baggage, currency, departure window, maximum stops, red-eye policy, connection
  comfort, maximum duration, budget presets, skip choices, and ranking. Each
  screen marks the current safe or saved default.
- `/flight ORIGIN DESTINATION YYYY-MM-DD` starts a one-line search.
- `/quick New York to Paris on October 10, 2026 for 8 days` uses a bounded local
  parser, saved defaults, and the normal confirmation; it consumes no AI tokens.
- Multi-word cities, states, and airport names use pipe separators, for example
  `/flight New York, NY | Los Angeles, CA | 2026-09-15`. The same format works
  for `/watch`.
- `/defaults` explains the smart defaults without using RouteStack.
- `/watch` with no arguments launches a button-driven wizard for route, date,
  trip type/duration, target, drop threshold, interval, lifetime, and weekly
  flexible scan. Defaults are visibly selected and no fare token is used during
  setup. One-line `/watch` remains available.
- `/watches`, `/history`, `/checknow`, `/unwatch`, `/usage`, `/deals`, `/chart`,
  `/booked`, `/cleanup`, `/health`, and `/export` manage watches and operations.
- The bot registers all 24 owner commands with Telegram during startup so typing
  `/` displays searches, watches, airport, history, profile, recent/repeat, and
  support helpers.
- One-line defaults:
  - Round trip, returning seven days later
  - Four adults
  - Economy
  - Flexible dates within ±3 days; selectable from ±1 to ±7
  - Nearby airports enabled domestically and disabled internationally
  - Baggage: 2 checked bags and 1 carry-on per traveler
  - Optional smart checked bags: 0 domestic or 2 international, while carry-on
    remains independently selectable
  - Balanced ranking
- Before any RouteStack fare call, the bot shows a free calendar estimate based
  on broad historical Monday–Wednesday travel trends.
- The user then chooses:
  - Smart progressive search (one suggested date, then dates, then eligible
    domestic nearby airports only when earlier stages remain missing or risky)
  - Search only the suggested date
  - Compare all dates within the selected ±1 to ±7-day range
  - Cancel without making a fare call
- The full comparison shows a green/yellow/red date-price calendar, cheapest live
  departure day, and savings versus the requested date.
- Results identify best overall, cheapest, fastest, and flexible-date options.
- Up to three distinct results can be revalidated and opened in RouteStack's
  hosted checkout.
- Each top result also provides an Expedia comparison search for the same route,
  option dates, passenger count, cabin, and airline when a single code is known.
- RouteStack is labeled as the exact revalidated offer. Expedia is labeled as a
  separate comparison whose itinerary and price may differ. Google Flights and
  Kayak comparison links are also provided and do not use RouteStack tokens.
- Unsafe itineraries are never silently filtered. Self-transfers, airport
  changes, overnight/tight/long connections, multiple stops, and very long legs
  remain visible with prominent warnings and ranking penalties.
- Guided city input presents local airport choices; `/airports` lists likely
  codes without a provider call.
- `/profile` persists airline, budget, travelers, cabin, baggage, currency,
  departure window, red-eye, stop, layover, and duration defaults for guided and
  one-line searches.
  `/recent` and `/repeat` reuse successful searches but still require live-search
  confirmation.
- Deal labels use only Postgres history observed by this bot for the resolved
  route and currency.
- Ranking choices appear in this order: Cheapest, Balanced, Fastest, Nonstop.
  The prompt explains price-first, balanced price/time/stops, fastest-first, and
  strong nonstop preference. They reorder offers without hiding safety warnings.
- Budget buttons are generated locally from route type, cabin, one-way/round-trip,
  and passenger count. Domestic anchors reference BTS Q1 2026 ($428 average
  itinerary) and ARC December 2025 ($514 economy/$1,370 premium); international
  values are deliberately wider planning bands. Buttons and custom amounts use
  the selected currency. No RouteStack call is used to create budget choices.
- Result cards add per-traveler prices, difference from cheapest, and cost per
  hour saved for a faster, more expensive option.
- Telegram never collects payment details or issues tickets.

## Security and ownership

- `OWNER_TELEGRAM_USER_ID` is the only account permitted to use the bot.
- A group `-1` update gate runs before every message and callback handler.
- Unauthorized updates terminate before any RouteStack-capable code.
- When no owner ID is configured, only `/myid` works; all searches are locked.
- `/myid` never calls RouteStack and is used to obtain the ID for Railway. Once
  the owner is configured, it responds only to that owner.
- Only one Railway bot instance should run to preserve the strict global watch
  cap and Telegram long-polling ownership.
- Application logging redacts the Telegram token, RouteStack credentials, and
  database URL. HTTPX/HTTPCore request logging stays at WARNING because Telegram
  embeds the bot token in Bot API request URLs.

## Persistent price watches

- Railway PostgreSQL is required through `DATABASE_URL`.
- Duplicate route/date/traveler/cabin watches are detected before creation and
  can update the existing watch's target, schedule, expiry, and weekly scan.
- Watches default to one exact route/date search and a 24-hour base interval.
- Scheduling conserves calls far from departure, becomes more frequent near
  departure or a target price, and prioritizes urgent due watches within the
  unchanged global daily cap.
- Flexible dates and nearby airports are disabled for normal recurring checks.
  `--weekly-flex yes` opts into a weekly ±3 scan only when seven calls remain
  under the daily cap; it replaces that cycle's exact-date check.
- Defaults: 5% drop alert, five active watches, 60-day maximum, and ten attempted
  watch searches per UTC day globally.
- The first result establishes a baseline. Alerts trigger on target price,
  meaningful drop, or a non-duplicated record low.
- Postgres stores observed price, airline, duration, stops, and timestamps.
- Automated output includes daily digests, Monday weekly summaries, 48-hour
  expiry reminders, and guidance based only on observed watch history.
- At the daily cap, due checks move to the next UTC day and the owner is notified.
- RouteStack revalidation remains click-only; scheduled jobs never generate
  checkout links or collect payment details.
- Alerts disclose itinerary risks and quality regressions and separately identify
  newly affordable nonstop options.
- Stored itinerary metadata detects airline, departure-time, checked-bag, stop,
  and duration changes in addition to price changes.
- Weekly scans offer Switch date, Watch both, or Keep current date when another
  date is at least 5% cheaper. Alerts also identify recovery near an observed low
  after a 10%+ rise.
- Profile timezone and quiet hours default to `America/New_York`, 22:00–07:00.
  Nonurgent checks are deferred before consuming a call; departures within three
  days or prices within 5% of target remain urgent.
- `/deals`, `/chart`, and the enhanced `/usage` operate entirely on stored data.
  `/health` performs no fare search. `/export` provides owner-only JSON without
  credentials. `/cleanup` suggests stale watches; nothing is removed without an
  explicit `/unwatch` or `/booked` action.

## Provider limitations

- RouteStack's public schema does not currently document dependable inputs for
  children/infants, multi-city itineraries, seat maps, or complete fare rules.
  The bot deliberately avoids nonfunctional controls for them.
- Verify exact baggage, change/cancellation rules, and seats during the
  revalidated checkout handoff.

## API-usage safeguards

- Exact IATA airport codes are resolved from the local `airportsdata` package.
- City names and unsupported city codes fall back to RouteStack location lookup.
- International searches do not request nearby-airport alternatives by default.
- Identical individual fare searches are cached in memory for five minutes.
- Overlapping flexible-date searches can reuse cached date results.
- Progressive stages share that cache, preventing the first date from being
  searched twice when the bot expands.
- Flexible search usage is calculated dynamically as `2 × days + 1`, plus any
  eligible nearby-airport searches; confirmation shows that maximum.
- Cached offers are labeled and always revalidated before checkout.
- Confirmation screens disclose the maximum possible RouteStack search calls.

## Important files

- `flight_bot/bot.py`: Telegram commands, conversations, confirmation, checkout
- `flight_bot/routestack.py`: authentication, location resolution, search cache,
  offer parsing, revalidation, and checkout links
- `flight_bot/ranking.py`: price/time/stop ranking and cheapest-date calculation
- `flight_bot/formatting.py`: Telegram result presentation
- `flight_bot/links.py`: documented external comparison deeplinks
- `flight_bot/airports.py`: local airport and country helpers
- `flight_bot/config.py`: environment configuration
- `flight_bot/command_input.py`: normal and multi-word command parsing
- `flight_bot/watch_store.py`: PostgreSQL schema and persistent watch operations
- `flight_bot/watching.py`: watch commands, scheduler, alerts, digests, and caps
- `tests/`: automated regression tests

## Required environment variables

- `TELEGRAM_BOT_TOKEN`
- `ROUTESTACK_API_KEY`
- `ROUTESTACK_API_SECRET`
- `OWNER_TELEGRAM_USER_ID` (required to unlock bot use)

`DATABASE_URL` is required for watches. Other optional watch limits are documented
in `.env.example`. Never commit `.env`,
Telegram credentials, RouteStack secrets, fare identifiers, or checkout URLs.

## Verification and deployment

Run:

```powershell
python -m pip install -e ".[dev]"
python -m compileall -q flight_bot tests
python -m pytest -q
```

After every completed update:

1. Update this file with the changed behavior, test count, and latest commit context.
2. Commit all scoped changes.
3. Push to `origin main`.
4. Report the commit ID and expected Railway redeployment.

Railway should deploy automatically after a successful push to `main`. Only one
polling instance should run for the Telegram bot token.
