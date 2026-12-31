# xAI (Grok)

**File:** `app/services/collectors/xai.py`

Credit balance and on-demand usage of the consumer Grok subscription through xAI's CLI chat proxy (server), plus per-turn usage events from the Grok CLI's session files (sidecar). The OpenAI-compatible `XAI_API_KEY` developer API is a separate product and is not used.

## At a glance

- **Strategy:** `api` only (OAuth bearer). The token's `iss` claim picks the backend: the CLI chat proxy, or Cursor's dashboard service for a [unified login](#unified-login-grok-build-2x).
- **Cards:** one credits card, `weekly` or `monthly` according to the billing response's `currentPeriod.type` (anything unrecognised is `monthly`), plus an optional USD on-demand card when `onDemandCap` is non-zero. The tier badge comes from a best-effort `/v1/settings` call. A unified login also adds a `Grok Bot` card for its separate allowance when Cursor reports a breakdown for it.
- **Events:** the server also reads per-request token usage for each unified (Cursor-issued) login from the Cursor dashboard billing-items API (`XAI_CLOUD_EVENTS_ENABLED`, default on); see [Usage events (cloud)](#usage-events-cloud).
- **Labels:** `data_source: api`; `input_source` is `sidecar`, `config` (pasted bearer) or `server` (environment variable). See [Card provenance labels](../collection_logic.md#card-provenance-labels).

## Credentials

The collector needs an access bearer (`xai_access`). A refresh token (`xai_refresh`) alone does not configure it.

| Source | Where | Runs in | Notes |
|---|---|---|---|
| OpenCode | `auth.json`, `xai.access` and `xai.refresh` | sidecar | On OpenCode v2 the same fields come from the `credential` table in `opencode.db` ([opencode.md](opencode.md)). |
| Grok CLI | `~/.grok/auth.json` or `$GROK_HOME/auth.json`, an xAI OIDC scope entry: `key` is the access token, `refresh_token` the refresh token | sidecar | Account identity is the entry's email, then its user id; otherwise tag it in the usual flow. |
| Grok CLI, unified | the same file, entry `cursor::session`: `key` is the access token | sidecar | Preferred over the xAI entry while it is valid. See [Unified login](#unified-login-grok-build-2x). |
| Environment | `GROK_OAUTH_TOKEN` | sidecar or server | Access token only, no refresh. |
| Settings paste | Providers, xAI | server | Stored as `provider_configs.api_key` and mirrored into the token cache's `xai_access`. |

**Origins and tags.** Sidecar sources get key-scoped origins. Because xAI issues a new refresh token on every refresh and the access JWT lasts about six hours, the fingerprint is taken from a stable claim of the access JWT, not from either token. Details: [Credential origins and operator tags](../architecture.md#credential-origins-and-operator-tags).

**Who refreshes.** xAI rotates its refresh token, so the server never refreshes a login a sidecar pushed; that would sign the CLI out. The login renews when the CLI next runs, or automatically when the sidecar runs with `--keep-alive`, which refreshes shortly before expiry and writes the result back to the CLI's own file (or the OpenCode v2 database). It renews the Grok CLI's file under Grok's `auth.json.lock`, so the two never spend one refresh token at once, and keeps the new login in a recovery file until it is written ([details](../sidecar.md#keep-alive-for-antigravity-claude-code-codex-minimax-code-and-xai-opt-in)). Logins configured on the server (Settings paste, environment) are refreshed by the server when a refresh token is present. See [Who refreshes an OAuth login](../architecture.md#who-refreshes-an-oauth-login) and [keep-alive](../sidecar.md#keep-alive-for-antigravity-claude-code-codex-minimax-code-and-xai-opt-in).

## Unified login (Grok Build 2.x)

Grok Build 2.x needs a unified plan and signs in through Cursor. `auth.json` then holds `cursor::session`, next to or instead of the xAI entry.

- **Selection:** the sidecar uses `cursor::session` when it has a `key` and is not expired (the JWT `exp`, else `expires_at`), otherwise the xAI entry. The credential card and the usage events use the same choice. An expired unified login with no xAI entry is still sent, so the card can report that the sign-in expired.
- **What leaves the machine:** the access token only, never its `refresh_token`.
- **Account:** the entry's `email` is normally `null`, and its `user_id` is never used as an account. The sidecar sends the login without an account; the server asks `GetMe` for the email (only that field is read), as it does for other [identity-pending logins](../architecture.md#credential-origins-and-operator-tags). The same email as an xAI login gives one account and one card.
- **Origin:** `file:<path>#<fingerprint of the user>`, apart from the xAI entry's `path:<path>#…`, so a tag on one never carries over to the other, and a new user is verified again rather than inheriting the old account.
- **Usage events:** they carry that origin. Until the account is known they are held under "Unassigned usage"; the sidecar re-sends them once it receives the account.
- **Never renewed by Runway:** neither `--keep-alive` nor the server touches it. An expired or refused login shows "run `grok login`".

The same allowance is read from `https://api2.cursor.sh` (a constant; the file's `api_origin` is ignored). All calls are `POST` with body `{}`, `Authorization: Bearer <key>` and `Connect-Protocol-Version: 1`.

| Endpoint (`/aiserver.v1.DashboardService/…`) | Purpose |
|---|---|
| `GetCurrentPeriodUsage` | `planUsage.totalPercentUsed` (absent in a valid period means 0) and `billingCycleEnd` (the reset), epoch milliseconds in strings |
| `GetPlanInfo` | Plan name and `includedUsagePeriod`, best effort; without it a cycle of up to 8 days is `weekly`, else `monthly` |
| `GetMe` | The account email, for identity verification only |
| `GetGrokBotUsageBreakdown` | Grok Bot's separate allowance: sum `weeklyLimitPpm` (or `billingCyclePpm`) `bySource` ppm, else `byBot`, divided by 10,000 for percent; best effort |

## Endpoints

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET https://cli-chat-proxy.grok.com/v1/billing?format=credits` | Bearer plus header `x-xai-token-auth: xai-grok-cli` | Credits and on-demand usage |
| `GET https://cli-chat-proxy.grok.com/v1/settings` | Same | Subscription tier (`subscription_tier_display`), best effort |
| `GET https://cursor.com/api/dashboard/v2/query-billing-items` | Cookie `WorkosCursorSessionToken=<JWT sub>::<key>` | Per-request token usage of a unified login (cloud events collector) |

The collector checks the JWT expiry before calling. An expired token with no refresh token, or a 401/403, gives an `auth_failed` card.

## Usage events (cloud)

The usage page at `grok.com/dashboard/usage` is backed by Cursor's dashboard billing-items API, which lists the requests made with a unified (Cursor-issued) Grok login: Grok Build/Cursor (`product: "cursor"`) and Grok Bot (`product: "grok-bot"`). Local Grok CLI transcripts rarely carry token counts, so a server-side collector fills that gap.

- **Collector:** `app/services/xai_cloud_events.py`, a background loop in the server (`XAI_CLOUD_EVENTS_ENABLED`, default on; `XAI_CLOUD_EVENTS_INTERVAL_SECONDS`, default 300). It runs for each `xai` account that holds a Cursor-issued `xai_access` token (the unified login the sidecar forwards) and does nothing for an account without one.
- **Auth and identity:** the `xai_access` JWT must have Cursor's issuer and a `sub`; the collector sends `Cookie: WorkosCursorSessionToken=<sub>::<key>` (the key is never logged) and calls `GetMe` to check that the token's email matches the account. A mismatched login reads nothing.
- **Endpoint:** `GET https://cursor.com/api/dashboard/v2/query-billing-items?scope=user&startTime=<ISO>&endTime=<ISO>&pageSize=100[&cursor=<nextCursor>]`. The endpoint accepts a window of at most 31 days, so longer windows are split into 30-day chunks newest first. The response is `{data, pagination: {hasMore, nextCursor}}`; the ledger keeps about 90 days. A cycle stops after 100 pages (10,000 items); a capped first read schedules a backfill below the covered window, while a capped ongoing cycle schedules its unread stretch as a pending gap inside the covered window (the sidecar's copies there were already superseded, so the cloud must read them rather than leave a hole).
- **Mapping:** each item with token meters becomes one event. `billingItemId` is the event id (`xai-cloud|<id>`); `prompt-text-tokens` is uncached input, `completion-text-tokens` output, `cached-prompt-text-tokens` cache read and `cache-write-text-tokens` cache write. `displayExtras.model` is normalized: an effort suffix (`-high`, `-xhigh`, ...) moves into `effort`, and a `-fast` suffix stays part of the model id (so `grok-4.7-xhigh-fast` prices as `grok-4.7-fast`). Products map to source apps `grok_build` and `grok_bot`; an unknown product maps to `xai_cloud`. Events carry `account_source="cloud"` and sidecar id `xai-cloud`, which is reserved server-side. Items without token meters are skipped.
- **Cost:** a positive `pricing.contracted` in USD is kept as the reported cost. Included/free items report zero, so Runway estimates their API-equivalent value from the seeded xAI/Grok Build rates instead (`pricing_seed_rows/xai.py`): Grok 4.7/4.6/4.5/4.3/4.20 long-context tiers at 200k prompt tokens, explicit Fast rows, Composer 2.5, and the Grok Build third-party models. `auto` (served model unknown), `grok-bot-*`, `grok-voice-3.0` and internal slugs such as `jev-*` have no published per-token rate and stay unpriced while still recording tokens.
- **Restart point and holes:** the first cycle of an account with no stored unified-login sidecar events (`source_app="xai_cli"`, `credential_origin` scheme `file:`) reads the full 90-day retention. An account that already holds some starts covering from now. When an account fails or has no usable credential its coverage lapses at once; on recovery the collector skips the failed stretch, records it in `holes_json` and leaves those requests to the sidecar. A paused collector resumes after the two-day freshness window.
- **Same requests as the sidecar:** while an account's cloud ledger is healthy and fresh, the ingestor drops the sidecar's unified-login `xai_cli` events (origin scheme `file:`) inside the covered window; direct xAI login events (`path:`) and other client apps are always kept. A capped backfill or pending-gap step replaces the account's unified-login sidecar rows of the stretch it covered in the same transaction that stores the cloud copy (`app/services/maintenance/xai_cloud_overlap.py`). Pending copies of covered unified requests are retired with the cycle's commit so they do not linger in Unassigned usage. Pending unified events are held until the sidecar verifies their account; once resolved, the normal rule drops the copy if cloud-covered.
- **State:** `xai_cloud_state` holds each account's watermark, covered window, scheduled backfill and last outcome (`ok`, `truncated`, `no_credentials`, `session_invalid`, `account_mismatch`, `identity_unknown`, `api_error`, `api_unavailable`, `error`, `state_unavailable`).

## Usage events (sidecar)

- **Source:** two Grok session layouts are read under `$GROK_HOME` (default `~/.grok`):
  - `sessions/<url-encoded-cwd>/<session-id>/updates.jsonl`: `turn_completed` updates from the interactive and headless CLI. `signals.json` is ignored: its `totalTokensBeforeCompaction` is a cumulative context size, not session usage. A directory without `updates.jsonl` yields no events (see [Interactive sessions on Windows](#interactive-sessions-on-windows)).
  - `agent-host/sessions/<session-id>/usage.json`: completed Grok Build 2.x agent-host turns. A sibling `meta.json` supplies `workspacePaths[0]` as the event `cwd`; the session ID comes from the payload or `meta.json`, else the directory name. A turn without `endedAt`/`ended_at` is still in progress and is skipped.
- **Event id:** stable, from session, turn/prompt and model: `xai|grok|<session>|<prompt-or-turn>|<model>`. `updates.jsonl` uses `prompt_id`; `usage.json` uses `turnId` (or `turn-<turnNumber>` when absent). Replays overlap the watermark by one second so turns sharing a timestamp are kept; the server deduplicates on the id.
- **Watermark:** turns are selected by their `timestamp` (`updates.jsonl`) or `endedAt`/`ended_at` (`usage.json`) against the watermark, with the same one-second overlap.
- **Model resolution:** with `modelUsage` present, one event per model; otherwise the turn totals with the latest model selection in the update stream (`updates.jsonl`), or the turn's `primaryModelId`/`modelId` (`usage.json`). Grok's placeholder `default` model ID is normalized to `auto` (matching its Auto option and the cloud ledger) in `model_id` and the event id.
- **Tokens and cost:** input, cache-read, cache-create, output and reasoning are split so cached input and reasoning are not counted twice. Reported cost is included only when usage is complete and not marked partial.
- **Bootstrap:** `SIDECAR_BOOTSTRAP_DAYS` (90 days by default).
- OpenCode events with `providerID: "xai"` are retagged onto provider `xai`.
- Unified-login events (`credential_origin` scheme `file:`) are superseded by the cloud ledger's copies while that account is covered; direct xAI login events stay.

### Interactive sessions on Windows

Interactive TUI sessions on Windows have been reported to write no `updates.jsonl`, only `chat_history.jsonl`, `events.jsonl` and `signals.json` ([#701](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/701)). Such sessions produce no usage events, because neither of the other two logs carries token counts. Inspected on Windows with Grok CLI 1.0.62 only (macOS and Linux were not):

- `chat_history.jsonl`: `type` and `content` on system records; user records add `synthetic_reason` and may carry `prompt_index`; assistant records add `model_id`, `model_fingerprint` and `reasoning_effort`; reasoning records hold `id`, `status`, `summary` and `encrypted_content`. No input, output, cache or reasoning token counts and no cost.
- `events.jsonl`: `ts` and `type`; `turn_started` adds `session_id`, `turn_number` and `model_id`, `turn_ended` adds `outcome`. No token counts and no cost.

The inspected host held no TUI session with a completed turn: its one directory without `updates.jsonl` had no assistant reply and an empty `events.jsonl`, so the assistant, reasoning and turn fields above come from a headless session. Grok's bundled session guide describes `updates.jsonl` as the authoritative conversation log, without distinguishing modes.

To count these turns, Grok CLI would need to write `updates.jsonl` for TUI sessions too, or put per-turn input, output, cached and reasoning counts, the model and a stable prompt id in one of these logs. Runway does not estimate usage from message counts or `signals.json`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "xAI session expired, re-login with the Grok or OpenCode CLI" | Token expired with no usable refresh token, or xAI rejected it. Log in again with the CLI. |
| "xAI session expired, run `grok login`" | The unified login expired or was refused. |
| "xAI token expired; it renews when the CLI next runs" | The CLI owns the login. Run the CLI, or start the sidecar with `--keep-alive`. |
| "xAI quota response could not be parsed" | The billing payload changed shape; check the server log. |
| Card stays stale after a timeout or network error | No error card is raised for those; the next cycle retries. |
| A file-sourced login does not take the pasted-bearer tag | Check the origin shown in Fleet, Untagged Credentials and tag that. |

## Related files

| File | Purpose |
|---|---|
| `app/services/collectors/xai.py` | Quota collector |
| `scripts/sidecar.py` | Credential dispatch, identity selection, session discovery |
| `scripts/sidecar_pkg/identity.py` | Origin fingerprinting (`jwt_stable_subject`) |
| `scripts/sidecar_pkg/xai_renewer.py` | Keep-alive renewer (xAI entries only) |
| `scripts/sidecar_pkg/grok_lock.py` | Grok's `auth.json.lock` |
| `scripts/sidecar_pkg/renewal_recovery.py` | Recovery file for a renewed login |
| `scripts/sidecar_pkg/grok_login.py` | Which `auth.json` entry is used |
| `app/services/collectors/xai_cursor.py` | Cursor calls for a unified login (allowance, identity, session cookie) |
| `app/services/xai_cloud_events.py` | Cloud usage-event collector (Cursor billing items) |
| `app/services/xai_cloud_coverage.py` | Which sidecar events the cloud ledger supersedes |
| `app/services/maintenance/xai_cloud_overlap.py` | Backfill replacement of unified-login sidecar rows |
| `app/models/db_xai_cloud.py` | Per-account cloud collector state |
| `scripts/sidecar_pkg/event_extractors/xai.py` | Completed-turn event extraction |
| `scripts/sidecar_pkg/event_extractors/opencode.py` | OpenCode events retagged onto xAI |
| `app/core/registry.json` (`providers.xai`) | Credential rules and UI help text |
