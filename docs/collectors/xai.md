# xAI (Grok)

**File:** `app/services/collectors/xai.py`

Credit balance and on-demand usage of the consumer Grok subscription through xAI's CLI chat proxy (server), plus per-turn usage events from the Grok CLI's session files (sidecar). The OpenAI-compatible `XAI_API_KEY` developer API is a separate product and is not used.

## At a glance

- **Strategy:** `api` only (OAuth bearer). The token's `iss` claim picks the backend: the CLI chat proxy, or Cursor's dashboard service for a [unified login](#unified-login-grok-build-2x).
- **Cards:** one credits card, `weekly` or `monthly` according to the billing response's `currentPeriod.type` (anything unrecognised is `monthly`), plus an optional USD on-demand card when `onDemandCap` is non-zero. The tier badge comes from a best-effort `/v1/settings` call. A unified login gives the credits card only.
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

## Endpoints

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET https://cli-chat-proxy.grok.com/v1/billing?format=credits` | Bearer plus header `x-xai-token-auth: xai-grok-cli` | Credits and on-demand usage |
| `GET https://cli-chat-proxy.grok.com/v1/settings` | Same | Subscription tier (`subscription_tier_display`), best effort |

The collector checks the JWT expiry before calling. An expired token with no refresh token, or a 401/403, gives an `auth_failed` card.

## Usage events (sidecar)

- **Source:** `~/.grok/sessions/<url-encoded-cwd>/<session-id>/updates.jsonl` (under `$GROK_HOME` when set). It is the only session file read: a session directory without it yields no events (see [Interactive sessions on Windows](#interactive-sessions-on-windows)). `signals.json` is ignored: its `totalTokensBeforeCompaction` is a cumulative context size, not session usage.
- **Event id:** stable, from session, prompt and model. Replays overlap the watermark by one second so turns sharing a timestamp are kept; the server deduplicates on the id.
- **Model resolution:** with `modelUsage` present, one event per model; otherwise the turn totals and the latest model selection in the update stream.
- **Tokens and cost:** input, cache-read, cache-create, output and reasoning are split so cached input and reasoning are not counted twice. Reported cost is included only when usage is complete and not marked partial.
- **Bootstrap:** `SIDECAR_BOOTSTRAP_DAYS` (90 days by default).
- OpenCode events with `providerID: "xai"` are retagged onto provider `xai`.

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
| `app/services/collectors/xai_cursor.py` | Cursor calls for a unified login |
| `scripts/sidecar_pkg/event_extractors/xai.py` | Completed-turn event extraction |
| `scripts/sidecar_pkg/event_extractors/opencode.py` | OpenCode events retagged onto xAI |
| `app/core/registry.json` (`providers.xai`) | Credential rules and UI help text |
