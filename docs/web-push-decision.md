# Web Push delivery decision

Decision for #1939: **option D — stay with Discord/Slack webhooks now and
keep Web Push open as a future option, not approved for implementation**.
Issue #1939 stays open to track the deferred direction. No runtime code
changes now.

## Current state

- In-app attention banners (`webapp/src/features/home/Banners.tsx`) and
  Discord/Slack webhooks are the only notification surfaces.
- `webapp/src/sw.ts` is a Workbox `injectManifest` service worker for
  precaching, offline fallback and forwarding navigations to the network
  (`NetworkOnly` so forward-auth redirects are not masked). It has no
  `push` or `notificationclick` handler. There is no `Notification` /
  `PushManager` usage, no VAPID key, and no subscription storage or endpoint
  in the repository.
- The PWA manifest in `webapp/vite.config.ts` is installable
  (`display: 'standalone'`), but that only makes the app installable; it
  does not deliver alerts.
- Webhooks are configured in Settings → Alerts (`app/api/endpoints/system_webhooks.py`,
  all routes gated by `require_admin_key`). `WebhookConfig.credential_alerts`
  enables credential alerts; `app/services/webhooks.py` handles quota
  threshold alerts with hysteresis and `last_fired_at`, and
  `app/services/credential_alerts.py` handles credential status alerts with
  per-webhook dedup rows (`WebhookCredentialAlert`) and a re-arm window of
  `max(1800 s, 2 × poll interval)`. Both run from the poller
  (`app/services/poller.py`). The `alert_channels` Data Health check warns
  when no webhook has credential alerts enabled.
- Authentication is single-instance/self-hosted: `app/core/security.py`
  `resolve_auth` / `require_admin_key` accepts localhost, a forward-auth proxy
  identity, a session cookie, an API key or a scoped key. There are no
  per-user accounts to hang device subscriptions on.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A. Stay webhooks-only | Works with the phone/app closed today; no VAPID secrets, subscription storage, new endpoints, service-worker handlers or auth-boundary changes; no iOS PWA requirement | Requires a Discord/Slack webhook and app; no native browser notification; another service to configure |
| B. Web Push (VAPID + Push API) | Native desktop/mobile notification while Runway is closed, no third-party chat account; can reuse alert detection | Large surface: VAPID key management, subscription table and admin-gated endpoints, push sender, `sw.ts` handlers, Settings per-device opt-in, stale-subscription cleanup, payload schema; iOS Safari only supports it for installed home-screen PWAs (iOS 16.4+); high testing/ops cost |
| C. Notification API while a tab is open | Small, no backend or VAPID | Only works while the app is open; duplicates existing banners; permission prompt; does not solve the closed-app case |
| D. Stay webhooks-only now, keep Web Push open | Keeps the ops/security surface minimal while recording the full design for a future demand-driven approval | Same day-to-day limitations as A until someone asks for browser-native push |

## Decision

Option D:

- Do not add Web Push or the open-tab Notification API now.
- Keep Discord/Slack webhooks as the only off-device alert channel, and point
  operators to Settings → Alerts (already linked from the `alert-channel`
  banner) for closed-app notifications.
- Keep #1939 open as the tracker for the deferred Web Push option.
- Revisit only when there is explicit demand (for example an operator cannot
  use Discord/Slack mobile notifications) and a human has signed off on the
  scope and security model below.

## Constraints to resolve if Web Push is approved

- **Browser/platform limits:** Push requires HTTPS (secure context). iOS
  Safari supports Web Push only for web apps installed to the home screen on
  iOS 16.4+; plain mobile browser tabs are not enough. The install banner
  (`InstallHintBanner`) already exists for the PWA path.
- **VAPID key management:** generate a keypair; store the private key as a
  server secret (environment/config, never committed, logged or returned by
  an API); serve only the public key to the client; validate on startup and
  document rotation (rotation invalidates every subscription). VAPID config
  belongs in `app/core/config.py` and `docs/deployment.md`.
- **Subscription storage and endpoints:** a new table for subscriptions
  (endpoint, `p256dh`, `auth`, created/last-seen metadata), added through
  the forward-safe `init_db` ALTER list in `app/core/db.py` and models in
  `app/models/db_system.py` (or a sibling). Routes under
  `/api/v1/system/push-subscriptions` (list/create/delete) must use
  `require_admin_key` like `system_webhooks.py`, validate payload sizes and
  fields, and never log endpoint URLs as secrets. Support multiple devices for
  the single operator; prune subscriptions on push-service 404/410.
- **Service worker:** add `push` and `notificationclick` handlers to
  `webapp/src/sw.ts` with a defined payload schema, `showNotification`
  options (tag, renotify, icon), and click handling that focuses an existing
  tab or opens the relevant route. The existing navigation `NetworkOnly`
  route and offline fallback must stay intact so forward-auth redirects keep
  working; cover this in `webapp/src/sw.test.ts`.
- **Auth and forward-auth:** push delivery runs server → push service, not
  through the browser session, so it is unaffected by SSO expiry; clicking a
  notification navigates to the app, where the proxy may still require login.
  Subscription routes sit behind the same admin auth boundary as webhooks
  (including forward-auth deployments).
- **Trigger, dedup and timing:** reuse `credential_alerts.check_credential_alerts`
  semantics first (bad-status dedup, re-arm floor, healthy-since protection)
  and later consider quota threshold alerts from `webhooks.check_and_fire`.
  Dedup rows today key on a webhook id, so push needs either a channel-neutral
  dedup key or subscription-specific rows; delivery must run asynchronously
  with bounded timeouts and not fail a poll cycle or duplicate webhook sends.
- **Rate/quiet limits:** cap retries, clean stale subscriptions, and avoid
  notifying on reconciliation/backlog bursts.

## Follow-up breakdown if Web Push is later approved

Do not file these yet; #1939 tracks the deferred option. On approval, split
into four implementable issues:

1. **Backend config and subscription API** — VAPID settings in
   `app/core/config.py`, subscription model/table and `init_db` entry, and
   `/api/v1/system/push-subscriptions` list/create/delete endpoints with
   admin auth and validation.
2. **Push sender and alert integration** — a push sender service with
   VAPID signing, 404/410 cleanup and bounded timeouts, wired into
   `app/services/credential_alerts.py` dedup/re-arm flow (producer: poller;
   consumer: push sender).
3. **Service worker and client subscription flow** — `webapp/src/sw.ts`
   `push`/`notificationclick` handlers, payload schema, subscribe/unsubscribe
   helpers and tests in `sw.test.ts`.
4. **Settings UI** — per-device opt-in toggle and permission states
   (default/granted/denied/unsupported), device list/unsubscribe, and copy
   covering the iOS home-screen PWA requirement, wired to the subscription
   API.

## Out of scope

- Implementing Web Push or service-worker notification behavior now.
- The open-tab Notification API (option C), third-party push services, and
  changing existing webhook alerts or in-app banners.
