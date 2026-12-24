# Changelog

This file records notable changes to Escalane. It follows
[Keep a Changelog](https://keepachangelog.com/en/1.0.0/) and
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Archived] - 2026-12-07

Archived. The repository is no longer maintained; see ARCHIVE.md.

## [Unreleased]

### Upgrade notes

- The Compose network now has fixed addresses. Stop an existing stack once
  with `docker compose ... down` (without `--volumes`) before the upgrade.
- Behind a reverse proxy on the same host, set
  `TRUSTED_PROXY_CIDRS=172.30.57.1/32`. The API logs
  `forwarded_header_from_untrusted_peer` when the address is wrong.
- The API and the worker refuse to start with settings that cannot work, such
  as a loopback `BASE_URL` together with a live channel.
- API requests with unknown fields are refused. Escalation policies need an
  enabled target in step 0, and the policy ID must be `default`.
- `escalane_queue_overdue_age_seconds` and `escalane_worker_up` come from the
  API and stay visible when the worker is gone. Alert on both.

### Added

- German texts for the detailed errors of imports and policies in the console.
  The API keeps its English messages.
- Recovery of lost pages. Once a minute the worker compares open alarms of the
  last 24 hours with the policy and sends every page that is due but missing.
- Worker state in the metrics, in `/healthz/details`, on the system page and
  as a container health check.
- `occurred_at` in state callbacks, so that receivers can order them.
- `live_enabled` in simulated deliveries. It says whether the channel is set up
  for live use.
- An import preview that runs the whole import and shows what would change.
- Commands for backup, restore, upgrade, rollback and a reverse proxy, and a
  table of the answers that a phone can get.

### Changed

- A press on an active device without an active person, room or site raises an
  alarm and logs `trigger_device_incomplete`. It used to be refused.
- Requests without an `X-Admin-Key` are still refused, but no longer count as
  failed attempts that lock out the correct key.
- A button press is stored in PostgreSQL before Redis is involved. It is no
  longer lost while Redis is down. A press after the alarm was closed raises a
  new alarm.
- All SMS, Signal and webhook targets of a step are paged at the same time and
  before the Zammad ticket is created.
- The acknowledgement page says "You have this alarm" to whoever took it, also
  after a reload, and names that person to everybody else. A closed alarm shows
  neither person nor room.
- Seeds and policies are checked before they are stored: addresses against
  their channel, unknown or repeated keys, and records that active devices
  still need. Fields that a seed or a device request leaves out keep their
  value.
- Sorting by severity or status follows urgency. Exports apply the search and
  say when they are incomplete.
- Error pages, the activity timeline and the system page are translated.
- Opening more than ten unknown acknowledgement links a minute from one address
  is refused.
- Redis writes every change to disk before it answers.
- The image no longer installs a compiler and `libpq`. All dependencies come as
  wheels for amd64 and arm64.
- `make container-check` builds the image first and follows one alarm to its
  page. `make test-postgres-smoke` no longer falls back to `DATABASE_URL`.
- A release refuses a tag that is already published.
- Redesigned the console, the responder page, the static demo, the icon and the
  wordmark. A red head line says how many alarms wait for someone. Open alarms
  show the room first and an escalation lane: who has been paged, what failed and
  who is next. They stay above the closed ones on every page. The interface uses
  the self-hosted font Atkinson Hyperlegible Next (SIL OFL).
- The worklist renews itself and holds still while somebody works in it. It warns
  when the worker is not running.
- The console sorts by time or severity, because alarms are grouped by status.
- Moved the application to a root `src/escalane` package with explicit
  packages for configuration, persistence, security, providers, features,
  web routes, and workers.
- Moved migrations to a repository-level directory and made the
  root package the basis for CI, Docker builds, type checking, import-boundary
  checks, and release validation.
- Decoupled feature inputs from HTTP requests by using application commands.
  Moved notification workflows and webhook transport into dedicated modules.
- Moved alarm, master-data, policy, audit, and readiness queries and
  transactions out of the web routes and into the `alarms`, `configuration`,
  and `operations` features. The architecture check now rejects SQL, session
  calls, HTTP framework imports outside `web`, and imports of private names
  across modules.
- Target webhooks and signed state webhooks now share address resolution and
  one pinned-address transport. Each path keeps its own audit, metric, and
  retry behavior. The escalation-step and acknowledgement-note rules moved
  from the worker into `notifications`.
- Replaced the `contracts` package and `config/constants.py` with types and
  constants owned by their features. Moved the metrics registry into a
  `telemetry` package.
- CI, pre-commit, and the installed-wheel smoke check now run the Makefile
  targets, so local and CI verification share one definition. Pull requests
  also build and validate the Pages demo.
- Updated pinned `pyjwt` to 2.15.1, `urllib3` to 2.8.0 and the development
  dependency `filelock` to 4.3.2 to clear pip-audit advisories.

### Removed

- Removed the nested service package, duplicate webhook implementation,
  obsolete worker and route facades, and unused internal exports.
- Removed four exception classes that nothing raised (`ConnectorError`,
  `RateLimitError`, `AuthenticationError`, `AuthorizationError`), along with
  their unreachable handlers, two unused page-size constants, and the
  unreferenced `design-preview/` directory.

### Fixed

- A delivery task is retried after every failure. A database restart could end
  it for good, and the page was never sent.
- One slow or failing target no longer delays or stops the others, and a failed
  audit record no longer causes a second Zammad ticket.
- An unforeseen answer, such as the page of a proxy, no longer counts as a final
  refusal. Signal answers with HTTP 400 are repeated.
- Zammad receives tags in the form it expects, and `ZAMMAD_PRIORITY_ID_P0` is
  used.
- A client can no longer forge its address with an extra `X-Forwarded-For` line.
- Two open tabs of the same acknowledgement link both stay usable, and an
  expired form keeps what was typed.
- Bulk actions continue after a deleted alarm and report refused ones.
- Pressing Enter on a checkbox of the worklist no longer acknowledges an alarm.
- CSV exports cannot start a formula after a separator or a quote.
- An import that is repeated after a lock conflict keeps its audit record.
- `make package-check` stops at the first failure and refuses packages without
  an exact pin.
- The worklist search now treats `%` and `_` as plain characters. Searching
  `door_` no longer also lists `dooropen`.
- `make package-check` now stops when it cannot create its temporary
  directory, instead of building into the repository root.
- A short provider outage no longer drops a notification. The worker now
  retries a failed delivery up to 12 times over about six minutes instead of
  giving up after about 15 seconds. Initial notifications, like escalation
  steps, stop once the alarm has been acknowledged, resolved or cancelled; the
  Zammad ticket is still created.
- A re-armed acknowledgement note now reaches Zammad within about ten
  minutes. ARQ kept each finished event job's result for an hour under the
  same job ID and refused the re-armed event until it expired.
- Acknowledgement links opened at the same time no longer invalidate each
  other. Each link now keeps its own `ack_csrf` cookie, scoped to that link.
- An invalid entry in `YELK_IP_ALLOWLIST` or `TRUSTED_PROXY_CIDRS` now stops
  the API, worker and migration at startup and names the entry. Before, one
  bad allowlist entry made every device trigger fail with 403, and a bad
  proxy entry was silently ignored.
- The seed import now rejects an escalation target whose `channel` is not
  `email`, `sms`, `signal` or `webhook`, like the API and the console. Before,
  such a target was saved and then skipped at alarm time. Targets saved earlier
  with an unknown channel are now recorded as `permanent_error` instead of
  `skipped`.
- A non-ASCII admin key, CSRF value or import hash now gets the normal
  rejection instead of a server error. A wrong admin key with such characters
  now also counts toward the sign-in limit.
- Device triggers with an unknown token and with an inactive device now get
  the same 404 text, `Unknown or inactive device`, so a caller cannot tell
  them apart. The log keeps the exact reason.
- Fixed worker startup when ARQ reads Redis settings directly from the worker
  class. Settings still load lazily and use the configured Redis connection.
- Configuration edit forms now show stored values. They previously rendered
  empty, so saving a record could clear its optional fields.
- Unknown alarms and other missing records on console and responder routes
  now render the localized error page instead of raw JSON. API routes keep
  JSON errors.
- Acknowledge, resolve, cancel and note confirmations now appear on the alarm
  detail page instead of on the next worklist visit. Bulk, note and
  acknowledgement messages no longer show raw message keys.
- Live Signal delivery now uses the signal-cli-rest-api `/v2/send` contract
  (`number` and `recipients`). The new required `SIGNAL_SENDER_NUMBER` setting
  names the registered sender account.
- Zammad requests now authenticate with `Authorization: Token token=…`, the
  scheme Zammad uses for access tokens.
- `LOG_LEVEL` is now applied. API and worker events are written to stderr as
  JSON lines that keep their context fields, such as `request_id` and
  `alarm_id`; INFO events were previously dropped.
- The documented Compose commands and the Makefile docker targets now pass
  `--env-file .env`, so Compose reads the root `.env` instead of failing with
  "POSTGRES_PASSWORD must be set".
- `make bootstrap` accepts any CPython 3.14 release and only warns when it is
  not 3.14.7, the CI and container version. `.python-version` now names 3.14.7
  instead of 3.14.6.
- Simulated deliveries now appear on the console's simulation page and in
  `/v1/simulation/notifications` when the API and worker run in separate
  containers. Simulation records and the mock ticket counter are kept in Redis
  (newest 500) instead of process memory.
- Responders and operators now see the localized error page instead of raw
  JSON when an action conflicts with the alarm's current state (for example
  acknowledging an alarm that was already resolved), when submitted data is
  invalid, or when a form or query parameter fails validation. API routes keep
  their JSON errors. Error pages for failed console actions link back to the
  worklist.
- Acknowledging, resolving and cancelling an alarm now adds an entry with
  the actor and any note or cancel reason to the alarm's activity. These
  entries also appear in the alarm notes API with note types `ack`,
  `resolve` and `cancel`.
- Operator sessions no longer end 60 minutes after sign-in while the
  operator is active: console page views now renew the session cookie along
  with the server-side session. An idle console still signs out after 60
  minutes, and the worklist reloads to the sign-in prompt instead of showing
  stale data.
- Applying a configuration import now confirms the import and keeps the
  selected language.
- Valid acknowledgement links count only towards 120 requests per minute per
  client address, because everybody who was paged gets the same link. Unknown
  links are limited to 10. Without Redis, the page works and nothing is limited.
- Outside simulation, `ADMIN_API_KEY` must now have at least 32 characters,
  and five failed `X-Admin-Key` attempts per client address within a minute
  are answered with HTTP 429, matching the console sign-in limit.
- Email escalation targets now send the message to the target's address as an
  outgoing email article on the alarm's Zammad ticket, instead of opening a
  separate ticket with an internal note that mailed nobody.

## [0.4.0-alpha.1]

### Added

- English and German operator and responder pages, rendered on the server,
  with Redis sessions and CSRF protection. Added configuration, system,
  simulation, and activity views.
- Versioned master data with redacted administrative audit events.
- A transactional outbox that records alarm events, recovers them in order,
  and preserves job identifiers across retries.
- Public contribution, security-reporting, support, and release guidance.

### Changed

- Renamed the product, Python package, container image, logger, metrics, and
  release identifiers from Alarm Broker to Escalane.
- Packaged the Jinja templates and same-origin browser assets in the wheel.
- Made migrations, the API, and the worker use the same image in Compose,
  with optional pinning by digest.
- Made readiness checks fail until PostgreSQL and Redis are available and
  the database matches the packaged Alembic migration head.

### Security

- Restricted seed placeholders and rejected YAML aliases, cycles, excessive
  nesting, and excessive node counts.
- Required validated HTTPS endpoints for enabled Zammad, SendXMS, and signed
  callback delivery, with exact webhook host allowlisting.
- Restricted `BASE_URL`, hardened trusted-proxy handling, and prevented raw
  provider errors or credential-bearing URLs from entering logs and audit
  records.
- Added compare-and-set lifecycle transitions, safe keyset pagination,
  token-independent device identifiers, versioned administration writes, and
  atomic soft deletion.

### Removed

- Removed legacy package, image-variable, logger, and metric aliases.
- Removed unused connector settings, obsolete template loaders, and dead event
  publisher branches.

## [0.2.0] - 2026-04-19

### Added

- Database pool and slow-query settings.
- Request ID propagation from HTTP responses into alarm metadata.
- CSV export formula-injection protection.
- A multi-stage runtime image and PostgreSQL/Alembic package smoke checks.

### Changed

- Added optimistic lifecycle and trigger-idempotency handling.
- Moved browser session state to Redis and made cookie security settings
  follow the request’s HTTP or HTTPS scheme.
- Applied validation limits to editable alarm fields and enforced type checks
  in CI.

### Fixed

- Excluded soft-deleted alarms from queries, exports, dashboards, and bulk
  operations.
- Corrected response headers, status serialization, and packaged template
  discovery.

## [0.1.0] - 2024-01-15

### Added

- Alarm intake and lifecycle APIs, an operator interface, responder
  acknowledgement, SendXMS, Signal, Zammad and webhook delivery, rate limiting,
  source allowlisting, seed imports, health checks, and simulation support.
