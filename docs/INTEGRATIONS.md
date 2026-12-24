# Integrations

## Device trigger intake

The Yealink-compatible trigger route is:

```text
GET /v1/yealink/alarm?token=<device-token>
```

Set `YELK_TOKEN_QUERY_PARAM` to use a different query key. Outside simulation
mode, the request must come from an address in `YELK_IP_ALLOWLIST`. Escalane
accepts a forwarded client address only when the immediate peer belongs to
`TRUSTED_PROXY_CIDRS`.

Give each device its own token, an active person and an active room at an
active site. A device without them still raises an alarm, but the alarm names no
person or room, or a deactivated one. Keep admin keys separate from device tokens, and never log a trigger URL because it
contains the device credential.

What the phone gets back:

| Code | Alarm stored? | What to do |
|---|---|---|
| 200 | Yes. A second press within 30 seconds returns the open alarm | Nothing |
| 503 | Yes, but Redis is out of reach. The worker sends the pages as soon as it is back | Restore Redis |
| 400 | No, the token is missing in the URL | Correct the URL on the phone |
| 403 | No, the address is not allowed | Check `YELK_IP_ALLOWLIST` and `TRUSTED_PROXY_CIDRS` |
| 404 | No, the token is unknown or the device is inactive | Check the device in the console; the API log names the reason |
| 429 | No, more new alarms or refused tokens than `RATE_LIMIT_PER_MINUTE` allows | Wait a minute |
| 500 | No, PostgreSQL did not accept the write for several seconds | Press again; restore PostgreSQL |

Phones usually show every answer except 200 as a failure. A press after the
alarm was closed raises a new alarm.

## Delivery providers

Provider clients live in `src/escalane/providers/`. The notification package in
`src/escalane/notifications/` decides what to send and records the result. Once
ARQ receives an outbox event, the worker passes the notification to the selected
provider.

Escalane stores escalation routes in PostgreSQL instead of hard-coding them. A
policy links each escalation step to enabled `email`, `sms`, `signal`, or
`webhook` targets. Environment variables configure the provider connections;
seed imports or the operator console set the targets and delays for a particular
deployment. A target's `channel` must be exactly one of these four lower-case
names; the API, the console and the seed import reject any other value. The
sample seed contains placeholders, so replace those values before using it
outside a demonstration.

| Provider | Required configuration |
|---|---|
| Zammad | `ZAMMAD_API_TOKEN`, HTTPS `ZAMMAD_BASE_URL`, and deployment-specific group, customer, priority, and state values |
| SendXMS | `SENDXMS_ENABLED=true`, `SENDXMS_API_KEY`, and HTTPS `SENDXMS_BASE_URL`; optional sender/path overrides |
| Signal REST bridge | `SIGNAL_ENABLED=true`, `SIGNAL_CLI_ENDPOINT`, `SIGNAL_SENDER_NUMBER` (the registered signal-cli account in E.164 form), `SIGNAL_TARGET_GROUP_ID`, and optional path override |
| State callback | `WEBHOOK_ENABLED=true`, HTTPS `WEBHOOK_URL`, `WEBHOOK_SECRET`, and an allowed host |
| Generic webhook target | Exact host in `WEBHOOK_ALLOWED_HOSTS`; HTTP only in simulation mode |

Email targets add an outgoing email article to the alarm's Zammad ticket, so
the configured `ZAMMAD_GROUP` needs an email channel (sender address) in
Zammad. The message text is German.

Escalane authenticates to Zammad with an access token (`Authorization: Token
token=…`), so create `ZAMMAD_API_TOKEN` as a Zammad access token rather than an
OAuth2 token. Signal messages go to signal-cli-rest-api `POST /v2/send` with the
sender in `number` and the target in `recipients`. Use the group `id` that
`GET /v1/groups/<sender-number>` returns (it starts with `group.`) for
`SIGNAL_TARGET_GROUP_ID` and for Signal target addresses.

Zammad and SendXMS URLs cannot contain credentials and must use HTTPS. A Signal
bridge may use HTTP only on a controlled private network. Escalane signs the
state callback with HMAC-SHA256 and places the signature in
`X-Hub-Signature-256`. Callbacks are retried one by one and can arrive out of
order, so receivers should order them by `occurred_at`, the time of the change. A generic webhook still needs an exact host allowlist
entry and public-address validation when simulation mode permits HTTP.

Before deployment, test the real credentials, provider field identifiers,
idempotency behavior, and delivery results against each target system.
Simulation mode and the repository checks use controlled substitutes and cannot
prove that a live provider accepts or handles requests correctly.

## Simulation

With `SIMULATION_ENABLED=true`, Escalane replaces Zammad, SendXMS and Signal with
mocks and enables the simulation routes. This mode requires a loopback
`BASE_URL` and can exercise the application flow. It does not test provider
credentials, transport, rate limits, idempotency, or actual delivery.

**Webhooks are not simulated.** Webhook targets and the state callback send real
requests, with the name, the room and the acknowledgement link, and may use
HTTP in this mode. Leave `WEBHOOK_ALLOWED_HOSTS` empty and `WEBHOOK_ENABLED` off
unless you want to test a receiver.

Mock notification records and ticket counters are kept in Redis (newest 500)
and are shared by the API and worker. The mocks use the settings of the live
connectors, and `live_enabled` in each record says whether that channel would
deliver outside simulation mode. The clear action removes the records. They
cannot serve as delivery evidence.
