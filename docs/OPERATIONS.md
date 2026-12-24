# Operate Escalane

The included Compose stack is a starting point for deployment. It exposes the
API only on `127.0.0.1:8080`. You must provide TLS termination, external
monitoring, and scheduled backups for the environment where you run it.

## Start, inspect, and stop the stack

Build and start all services:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml up -d --build
```

Add `--wait` when a script continues right after this command. Compose then
returns once the API and the worker are healthy.

This command builds and runs the local checkout. If you deploy a published
image, use the commands in [Upgrade an installation](#upgrade-an-installation)
instead, and keep `ESCALANE_IMAGE` in `.env`. Without it, Compose falls back to
the local tag `escalane:local`.

Check their status and review logs from the migration, API, and worker:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml ps
docker compose --env-file .env -f deploy/docker-compose.yml logs migration api worker
```

The API and worker write application events to stderr as one JSON object per
line, with context such as `request_id` and `alarm_id`. `LOG_LEVEL` (default
`INFO`) sets the minimum level.

Stop the stack while keeping its persistent volumes:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml down
```

Adding `--volumes` deletes the PostgreSQL and Redis volumes. Use it only when
that data is intentionally disposable.

## Check health and readiness

`/healthz` shows whether the API process is alive. `/readyz` also checks
PostgreSQL, Redis, and the expected migration revision:

```bash
curl --fail http://127.0.0.1:8080/healthz
curl --fail http://127.0.0.1:8080/readyz
```

Both can be green while nobody is paged, because they do not check the worker.
Watch the worker as well:

- `docker compose ... ps` shows the worker as unhealthy when it stops reporting.
  Docker does not restart an unhealthy container by itself.
- `/healthz/details` answers 503 and names the worker when it is missing.
- The metric `escalane_worker_up` is 0 when the worker is missing, and
  `escalane_queue_overdue_age_seconds` grows while due work waits. Alert on both.

The detailed health endpoint and metrics require `X-Admin-Key`. Their output
contains operational details, so give access only to trusted systems and
operators.

## Understand stored state and delivery

PostgreSQL is the durable record for alarms, configuration, audit entries, and
the ordered outbox. Redis stores ARQ jobs, browser sessions, and rate limits.
Back up PostgreSQL. Redis needs no backup: if its data is lost, operators sign
in again, and the worker rebuilds the missing pages of open alarms from
PostgreSQL.

Escalane commits an alarm event and its outbox row before it submits the ARQ
job. The worker then calls the provider and records the delivery result. Watch
for pending outbox rows, failed jobs, provider failures, Redis memory pressure
and rejected writes, exhausted database connections, and readiness failures.
Providers can receive the same delivery more than once because delivery is at
least once.

## Back up PostgreSQL

Write each backup to a new file and give it its final name only after it has
been checked. A failed run then never replaces a good backup:

```bash
backup="escalane-$(date +%Y%m%dT%H%M%S).dump"
docker compose --env-file .env -f deploy/docker-compose.yml exec -T postgres \
  pg_dump -U alarm -d alarm -Fc > "$backup.partial" \
  && docker compose --env-file .env -f deploy/docker-compose.yml exec -T postgres \
  pg_restore --list < "$backup.partial" > /dev/null \
  && mv "$backup.partial" "$backup" && echo "Saved $backup"
```

Copy the file to another machine. Test a restore in a separate environment
before you depend on it.

## Restore PostgreSQL

The commands load the backup into a second database first. Only when all of it
has arrived do they stop Escalane and exchange the names of the two databases.
The current data stays available under a dated name. The block ends at the first
line that fails.

Put the name of your backup into the first line:

```bash
( dump="escalane-<time>.dump"
  previous="alarm_before_$(date +%Y%m%d%H%M%S)"
  compose() { docker compose --env-file .env -f deploy/docker-compose.yml "$@"; }
  compose exec -T postgres pg_restore --list < "$dump" > /dev/null \
  && compose exec -T postgres \
    dropdb -U alarm --maintenance-db=postgres --if-exists alarm_restored \
  && compose exec -T postgres createdb -U alarm --maintenance-db=postgres alarm_restored \
  && compose exec -T postgres \
    pg_restore -U alarm -d alarm_restored --single-transaction --exit-on-error < "$dump" \
  && compose stop api worker \
  && compose exec -T postgres psql -U alarm -d postgres --single-transaction -v ON_ERROR_STOP=1 \
    -c "ALTER DATABASE alarm RENAME TO $previous" \
    -c "ALTER DATABASE alarm_restored RENAME TO alarm" \
  && compose run --rm --no-deps migration \
  && compose up -d --wait --no-deps api worker \
  && curl --fail http://127.0.0.1:8080/readyz \
  && echo "Restored. The previous data is in the database $previous." )
```

From `stop` until the end, presses are refused and nobody is paged, so make
sure that alarms reach people in another way. If a line after `stop` fails,
start Escalane again with
`docker compose --env-file .env -f deploy/docker-compose.yml up -d --wait --no-deps api worker`.

After the restore, open the worklist and look after every open alarm yourself.
Escalane sends only the pages that the backup does not list as sent, and only
for alarms younger than 24 hours.

Delete the previous database when you are sure that nobody needs it.

## Upgrade an installation

1. Take a backup as shown above. A rollback needs it.
2. Update the checkout to the tag of the release. The Compose file belongs to
   the image.
3. Put the image digest into `.env`, so that every later command uses the same
   image:

   ```text
   ESCALANE_IMAGE=ghcr.io/sebastianspicker/escalane@sha256:<digest>
   ```

4. Only when you come from a version before 0.4.0: the Compose network has fixed
   addresses now. Behind a reverse proxy on the same host, set
   `TRUSTED_PROXY_CIDRS=172.30.57.1/32` in `.env`. Then remove the old network.
   From here on, presses are refused and nobody is paged until step 5 is done:

   ```bash
   docker compose --env-file .env -f deploy/docker-compose.yml down
   ```

5. Migrate, then replace the API and the worker. The block ends at the first
   line that fails:

   ```bash
   ( compose() { docker compose --env-file .env -f deploy/docker-compose.yml "$@"; }
     compose pull migration api worker \
     && compose up -d --wait postgres redis \
     && compose run --rm --no-deps migration \
     && compose up -d --wait --no-deps --force-recreate api worker \
     && curl --fail http://127.0.0.1:8080/readyz )
   ```

6. Press the button of one device and check that the page arrives.

If the migration fails, the running API and worker stay in place. After step 4
there are none: put the previous digest into `.env` again and start them with
`docker compose --env-file .env -f deploy/docker-compose.yml up -d --wait --no-deps api worker`.
A failed migration leaves the schema as it was.

## Roll back an upgrade

An older image does not know newer migrations, so the current image has to undo
them first. If the release added no migration, skip the `downgrade` line. From
`stop` until the end, presses are refused and nobody is paged.

```bash
docker compose --env-file .env -f deploy/docker-compose.yml stop api worker \
  && docker compose --env-file .env -f deploy/docker-compose.yml run --rm --no-deps migration alembic downgrade <old-revision>
```

Then set `ESCALANE_IMAGE` in `.env` to the previous digest and start it without
the migration service:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml up -d --wait --no-deps --force-recreate api worker \
  && curl --fail http://127.0.0.1:8080/readyz
```

If a downgrade is not possible, restore the backup from before the upgrade with
the previous image in `.env`.

## Put Escalane behind a reverse proxy

Keep the Compose port bound to loopback and terminate TLS at a separately
managed reverse proxy. Set `BASE_URL` to the HTTPS origin that users can reach.

The proxy has to set two headers and overwrite whatever the client sent:

| Header | Value |
|---|---|
| `X-Forwarded-For` | Address of the client |
| `X-Forwarded-Proto` | `https` |

For nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    # Paths and queries contain tokens, and the error log would repeat them
    # whenever the API is down.
    access_log off;
    error_log /var/log/nginx/error.log crit;
}
```

Escalane reads these headers only from the addresses in `TRUSTED_PROXY_CIDRS`.
A proxy on the Docker host does not appear as `127.0.0.1` inside the container
but as the gateway of the Compose network, which has a fixed address:

```text
TRUSTED_PROXY_CIDRS=172.30.57.1/32
```

A changed `.env` takes effect only when the containers are created anew:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml up -d --wait --no-deps --force-recreate api worker
```

Check it with one press. If the address is wrong, devices get 403, and the API
logs `forwarded_header_from_untrusted_peer` with the address to use and
`ip_not_allowed` with the address it saw. Do not add the gateway, or a range
that contains it such as `172.16.0.0/12`, to `YELK_IP_ALLOWLIST`: that admits
every client of the proxy, and the first of these two events is then the only
sign of it.

If `172.30.57.0/24` is already in use in your network, change the subnet and the
gateway in `deploy/docker-compose.yml` together with `TRUSTED_PROXY_CIDRS`.

Keep acknowledgement URLs and trigger tokens out of logs.

See [Security](../SECURITY.md) for the rest of the deployment controls.

## Recover queued work and retry delivery

Recovery is bounded by three settings:

- `RECOVERY_EVENT_LIMIT`: a recovery run handles no more than this many events.
  The default is 5,000, and the accepted range is 1 to 100,000.
- `OUTBOX_BATCH_SIZE`: within that run, Escalane locks and commits at most this
  many rows per transaction. The default is 25, and the accepted range is
  1 to 500.
- `RECOVERY_BUDGET_SECONDS`: limits how long recovery should spend between
  batches. Its default is 10 seconds and its maximum is 300 seconds. This is a
  soft budget rather than a provider timeout: a slow Redis request may keep a
  batch running beyond it.

When one alarm stream fails, recovery blocks that stream for the rest of the
run and continues with other streams. Stable ARQ job identities prevent a
second job while the first one for the same event is still queued, waiting to
retry, or running. An event that is published again after its job finished runs
again; its delivery records stop a repeat send unless the earlier provider
result was unclear.

The worker retries a failed delivery up to 12 times over about six minutes.
The waits double from 1 second up to 60 seconds. After the last try the
activity of the alarm shows that the step gave up. While the alarm is open and
younger than 24 hours, the worker tries again later: first after ten minutes,
then at growing intervals. The same recovery finds pages that were lost with
the queue. Initial notifications and escalation steps are sent only while the
alarm is still triggered; the Zammad ticket is created either way.

All targets of a step are paged at the same time. SMS, Signal and webhook
targets come first, then the Zammad ticket, then email, which needs the ticket.
A slow or failing target does not delay the others. Delivery is at least once:
if the database cannot record a page that was sent, it is sent again.

A clear refusal by a provider, such as HTTP 401 or 404, is recorded as
`permanent_error` and not repeated. Anything unforeseen counts as temporary.
When a step has reached nobody, the worker logs `escalation_step_reached_nobody`
and counts it in `escalane_worker_events_total`.

## Change the policy while alarms are open

A new policy applies to open alarms from the next step on. Steps that are
already queued keep their time and use the targets that are enabled when they
run. A step that you remove is skipped. The worker adds a new step to open
alarms within a minute. The console shows the times of the new policy, also for
steps that are already queued with the old delay.

Delivery audit lookups use a logical key scoped to the alarm, channel, and
target. During acknowledgement recovery, Escalane first
removes completed and permanently rejected deliveries for the alarm's current
ticket, then applies the candidate limit.

Webhook connections are cached by their original scheme, host, and port, up to
64 origins. Escalane still validates DNS and pins the resolved address for each
delivery. It may evict idle clients, and it uses a temporary client when all
cached clients are busy. Different origins do not share a client just because
they resolve to the same IP address. Worker shutdown closes the pool.

## Interpret the dashboard and history limits

The dashboard polls every 15 seconds and uses a revision stored in PostgreSQL.
Database triggers update that revision in the same transaction whenever
visible alarm data or displayed person and room names change. This includes
writes from imports and application services. A rolled-back transaction does
not change the committed revision.

Status counts are cached in Redis for up to 60 seconds under the database
revision. A new revision immediately changes the cache lookup. Before Escalane
stores a count, it checks the revision again. If Redis is unavailable, it reads
the counts from PostgreSQL. The dashboard worklist and its cache both omit
soft-deleted alarms.

Configuration lists show 50 records by default and allow up to 100 per page,
ordered by resource ID. Alarm details show the newest 50 timeline entries in
chronological order. Select **Older activity** to move through earlier entries;
the creation event is on the earliest page. The links work without JavaScript.
In the drawer, older entries load incrementally and a failed request offers a
retry.

## Interpret metrics

HTTP metrics use the matched route template as the route label. Static assets
use `/admin/assets/{path}`, misses use `unmatched`, and unsupported HTTP methods
use `OTHER`. Alarm IDs, acknowledgement capabilities, and arbitrary request
paths do not appear in metric labels.

These latency histograms report seconds in fixed buckets and do not include
target labels:

- `escalane_http_duration_seconds`
- `escalane_provider_delivery_duration_seconds`
- `escalane_redis_enqueue_duration_seconds`
- `escalane_connection_acquisition_duration_seconds`

Connection acquisition measures pool wait plus connection setup. Provider and
queue timing includes failed attempts. API counters belong to the individual
API process that exposes them.

Every 15 seconds, the most recently reporting worker stores a bounded snapshot
in Redis with a 45-second expiry. Its histogram names start with `worker_`.
These values describe one worker, not the combined total for a worker fleet.
Escalane omits an expired or unavailable worker snapshot. The API itself reports
`escalane_worker_up` and `escalane_queue_overdue_age_seconds`, so these two are
also present when the worker is gone.

`escalane_outbox_pending` and `escalane_outbox_oldest_age_seconds` report the
current durable backlog. `escalane_worker_overdue_queue_age_seconds` ignores
ARQ jobs scheduled for the future.
`escalane_worker_heartbeat_timestamp_seconds` records when the worker was
observed. Pool gauges report the pool size, checked-out connections, configured
capacity, and utilization, where utilization is checked-out connections
divided by capacity. Injected engines that do not expose capacity metadata omit
capacity and utilization.

Historical alarm and notification totals use a ten-second Redis cache and fall
back to PostgreSQL when Redis fails. Historical alarm totals include
soft-deleted alarms, unlike the dashboard counts. Historical totals and worker
snapshots may also come from different observation times.

## Upgrade or roll back migration 0008

Migration `0008` must finish before the new API or worker starts. It adds the
nullable notification logical key, backfills it in batches of 1,000 records,
adds an index, and creates the dashboard revision and its triggers. The batches
bound statement size and application memory, but PostgreSQL holds the
migration's DDL and row locks until the transaction commits. Test the migration
against a representative restored database and schedule a maintenance window
for the real upgrade.

Older application versions can insert null logical keys after migration
`0008`. New readers retain SQL payload matching for those records. This
compatibility does not prove that an old image is safe to deploy, because
readiness checks require a specific Alembic head.

Do not downgrade the schema while new processes are running. A downgrade
removes the logical keys and dashboard revision state and preserves audit
payloads. Run it from the image that contains `0008`, because an older image
does not know that revision:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml run --rm --no-deps migration alembic downgrade 0007
```

[Roll back an upgrade](#roll-back-an-upgrade) shows the steps around it. A later
upgrade creates a new revision epoch.

## Troubleshoot common failures

If `/readyz` fails, inspect the PostgreSQL, Redis, migration, API, and worker
logs. Then check that `DATABASE_URL` and `REDIS_URL` point to endpoints the
containers can reach.

For a delivery failure, review the worker log and delivery audit. Confirm that
the provider is enabled, its credentials are available, and the destination
passes validation.

If a press gets an error, look for these events in the API log:

| Event | Meaning |
|---|---|
| `ip_not_allowed` | The address is not in `YELK_IP_ALLOWLIST`; see the section on reverse proxies |
| `trigger_device_rejected` | The press was refused. If the token is known, one of the next two events comes before it |
| `trigger_device_inactive` | The device is deactivated |
| `trigger_device_incomplete` | The alarm was raised, but the device has no active person, room or site; `problems` names it |
| `alarm_create_failed` | PostgreSQL refused the write; the press was tried again for several seconds |

A browser session ends 60 minutes after the last page that somebody opened or
the last button that somebody pressed. The worklist renewing itself does not
count, so a screen that nobody touches changes to "Signed out" and shows no
alarms. Do not rely on such a screen: make sure that pages reach a phone.

Browser sessions survive a restart of Redis. To sign everybody out, or after the
key became known to somebody, change `ADMIN_API_KEY` in `.env` and create the
containers anew. `docker compose restart` keeps the old key:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml up -d --wait --no-deps --force-recreate api worker
```
