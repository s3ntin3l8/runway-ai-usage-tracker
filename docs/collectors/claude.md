# Claude

**File:** `app/services/collectors/anthropic.py` (provider `anthropic`) and `app/services/collectors/anthropic_console.py` (provider `anthropic_console`)

Claude subscription quotas (Pro/Max, via OAuth or a claude.ai session), Claude Console prepaid credit, and the Claude Code / Cowork usage events the sidecar extracts. The server reads no credential files; every local login arrives through the sidecar.

## At a glance

**`anthropic`** (display name Claude Pro). `STRATEGIES` in `anthropic.py`, in order:

| Strategy | Label | `data_source` | Endpoint |
|---|---|---|---|
| `oauth` | OAuth API | `api` | `api.anthropic.com/api/oauth/usage` |
| `web` | Web API | `web` | `claude.ai/api/organizations/{orgId}/usage` |

Cards: `Session` (5h, `session`), `Weekly` (7d, `weekly`), per-model weekly windows the API reports (for example `Opus Weekly`), `OAuth Apps`, and `Extra Usage`; the web strategy can add a prepaid `Balance` card. `input_source` is `sidecar` when the credential was pushed by a sidecar, `config` when it was pasted in Settings, and `server` when it came from the server's `CLAUDE_SESSION_TOKEN`.

**`anthropic_console`** (display name Claude Console). One strategy, `web`, one `Balance` card (`window_type: rolling`, `data_source=web`, `input_source=config`), polled every 15 minutes.

The sidecar adds `data_source=local`, `input_source=sidecar` data: the statusline file (below) and per-message events. See [Card provenance labels](../collection_logic.md#card-provenance-labels) for how primary and enrichment data merge.

## Credentials

| Source | Where it comes from | Runs in | Notes |
|---|---|---|---|
| `CLAUDE_SESSION_TOKEN` | Environment variable | server | A claude.ai `sessionKey` (or full Cookie header) the server holds itself. Proven like a pasted cookie (see [Server-held credentials](#server-held-credentials)), then collected as one more source of the account it belongs to. |
| `CLAUDE_CODE_OAUTH_TOKEN` | Environment variable | sidecar | Not collected by the server: a `claude setup-token` token is inference-only, and Claude refuses it the account profile and the usage (HTTP 403). |
| `~/.claude/.credentials.json` | Claude Code login, paired with `~/.claude.json` for `oauthAccount` identity | sidecar | Also `<Claude config dir>/oauth_creds.json` and `CLAUDE_CONFIG_DIR`. Defined in `app/core/registry.json`. |
| macOS Keychain `Claude Code-credentials` | Claude Code login on macOS | sidecar | Includes configured-directory service variants; the file above is only a fallback there. |
| Claude Desktop OAuth cache | `config.json` under Claude Desktop's Application Support directory (`oauth:tokenCacheV2`, legacy `oauth:tokenCache`) | sidecar, macOS | Forwards access tokens and expiry, never refresh tokens. See [macOS](#macos). |
| `sessionKey` cookie for `claude.ai` | Browser cookie stores, or Claude Desktop's cookie store on macOS | sidecar | Automatic discovery; the web strategy uses it when OAuth is unavailable. |
| Manual cookie bundle | Settings → Providers | server | Paste the full Cookie header of a `claude.ai/settings/usage` request (see below). |
| `sessionKey` cookie for `platform.claude.com` | Browser cookie stores ([by browser](../troubleshooting.md#claude-console-cookie-by-browser)), or pasted in Settings (Claude, Console API credits) | sidecar / server | Console only. A bare value or a full Cookie header is accepted. |
| `~/.claude/statusline.json` | Claude Code statusline | sidecar | Used only when modified in the last 5 minutes; emits Session and Weekly cards tagged `local`. |

A login on a machine's own `~/.claude` is never refreshed by the server (Anthropic's refresh tokens are single-use). With the sidecar's `--keep-alive` the sidecar renews it and writes it back, except a protected macOS Keychain login (normal on current macOS), which only Claude Code renews; see [Keep-alive](../sidecar.md#keep-alive-for-antigravity-claude-code-codex-minimax-code-and-xai-opt-in). A login the server holds itself (Settings or env) is refreshed by the server.

When a discovered email matches an enabled Claude account, the origin is attached to it. Otherwise the source shows in Fleet for assignment, and in Settings → Credentials as unassigned. A manually assigned origin wins over the discovered email.

### Server-held credentials

A Claude credential the server holds without a sidecar (pasted in Settings, or `CLAUDE_SESSION_TOKEN`) is proven before it is used: a cookie through `claude.ai/api/account`, an OAuth token through `api.anthropic.com/api/oauth/profile`. The member's email Claude returns is the account.

- **Settings paste.** The wizard's preview suggests the proven email. Saving creates that account (a `default` or hash placeholder takes the proven email) or adds the credential to it. A credential that proves a different account is refused with `409`, also for an account kept under a hash or `default` from before identities were proven: add the credential under its email and merge the old account into it. A proof Claude could not answer returns `503` and stores nothing; a credential Claude refused returns `422`. A cookie with exactly one usable organization also binds the account to it.
- **Several organizations.** A claude.ai session that reaches several usable organizations proves its member but no organization. The wizard lists them and saves the one picked; for a saved account (a pasted cookie, or `CLAUDE_SESSION_TOKEN`) the account form loads the list from the server, which proves the session it holds. The choice is proven before it is stored: an organization the session cannot read is refused with `422`, and an account already bound to another organization keeps it (`409`). Until one is picked the account publishes no usage, only an error card *Choose an organization in Settings*: claude.ai's first-listed organization is not the account's. A choice is kept: to correct a mistaken one, delete the account in Settings and add it again.
- **An account set up before its credential** (Settings → Providers → Add account → *Connect a credential later*, by email for claude.ai or organization ID for Console) waits for one: the first credential Claude proves belongs to it attaches to it, from any of these paths or a sidecar. See [Claude accounts set up before their credential](../api-reference.md#claude-accounts-set-up-before-their-credential).
- **`CLAUDE_SESSION_TOKEN`.** The server proves it in the background on the first collector sync, creates or binds the account, and adds the session as a `server:anthropic:env:CLAUDE_SESSION_TOKEN` source after the account's existing ones. Until then, or when Claude refuses it, the source shows under `default` with its health (`auth_failed`, `unavailable`); a failed proof is retried after 5 minutes, doubling up to 6 hours. A disabled or archived account, or one bound to another organization, does not take it; the source row then reads `unavailable`, with the reason in its last error. An account that was merged away is never re-created: the session follows the merge to the account it went into.

**Manual cookie bundle.** Log in to claude.ai, open DevTools, Network, load `claude.ai/settings/usage`, and copy the whole `Cookie` request header (or Copy as cURL). Paste it into the account's **Session cookie** field under Settings → Providers. A bare `sessionKey` works, but the full bundle is recommended so Cloudflare accepts the request; Runway mimics the browser's User-Agent and Client Hints.

## Endpoints

| Endpoint | Used by | Notes |
|---|---|---|
| `GET api.anthropic.com/api/oauth/usage` | `oauth` | Bearer token. |
| `GET api.anthropic.com/v1/organizations/me` | `oauth` | Identity fallback when the token holder is unknown. |
| `POST platform.claude.com/v1/oauth/token` | server-held logins | Refresh, only for logins the server owns. |
| `GET claude.ai/api/organizations` | `web` | Resolves the organization UUID. |
| `GET claude.ai/api/organizations/{orgId}/usage` | `web` | Quota windows. |
| `GET platform.claude.com/api/organizations/{orgId}/prepaid/credits` | `anthropic_console` | Private endpoint; the schema can change. |

## Claude Console

Console credit is a separate connection (Claude, Console API credits). The quota cookie cannot read Console billing and the Console cookie cannot read subscription quotas, and API keys do not work for the balance endpoint, so keep each credential in its own connection. Console cookies are stored with the normal credential encryption and must be replaced when the session expires. With one accessible organization it is selected automatically; add another connection to track another organization.

The sidecar discovers the Console cookie on macOS, Windows and Linux and sends one candidate per browser profile, each under its own origin (`cookie:anthropic_console/<browser>/<profile>/<store>#<fingerprint>`); a tag on one profile never applies to another. Outside macOS only the Console reads every profile; other providers still take the first cookie found. Chrome, Chromium and Edge on Windows cannot be read (App-Bound Encryption and a locked store) and are reported as unavailable; see the [browser table](../troubleshooting.md#claude-console-cookie-by-browser).

The card shows the full reported balance. Purchased credits and unexpired promotional grants explain the total; subscription credits carry `program_id=subscription_api_credit`. Grant expiry is shown as expiry. Credits can have product restrictions, shown in the connection overview. No token events or API spend are inferred from balance movements. A zero balance is valid. Auth, permission, transport and parse failures keep last-good data under the normal staleness policy and do not affect subscription quotas.

**Naming and billing.** An automatically discovered account is named after what it is: a subscription by the member's email, a Console account by the organization name (shared by all members). A plan publishes percentage quotas and bills as a subscription; a Console account publishes a prepaid balance and bills as pay-as-you-go. A claude.ai prepaid balance proves neither. The model is detected when the account is first recorded; a billing type nobody set is filled in on a later poll, and one set in Settings is never overwritten. For hand-added accounts, **Detect billing model** in the wizard only suggests a model; the operator's pick is saved. The identity a card proved (an organization-scoped one is marked `org: `) lives in the card's detail.

## Usage events (sidecar)

Source: `~/.claude/projects/**/*.jsonl` and `~/.config/claude/projects/**/*.jsonl` (plus `CLAUDE_CONFIG_DIR`), parsed by `scripts/sidecar_pkg/event_extractors/anthropic.py`. Only `assistant` records are read. Event id is `<message id>|<request id>` (message id alone without a request id), deduplicated on that pair. Within one parse, repeated records take usage from the record with the largest `usage.output_tokens` (the later record on ties); timestamp and identity come from the first record. Model ids are normalized by `normalize_anthropic_model` to `family-version` (`opus-4.7`, `sonnet-3.5`); date snapshots are dropped and pricing falls back to the bare family. Conversation text is not uploaded.

Claude Code and Cowork transcript messages send `streamed_usage: true`. When the original sidecar later reports a strictly higher output token count for the same event, the server refreshes its usage, cost, and rollups at the original timestamp. This also applies when the new report cannot resolve an account, in which case the stored attribution is used. Cross-host replays remain duplicates. With the same attribution, equal or smaller output leaves the stored usage as-is, even if input or cache counts grew.

Per-message columns on `usage_events`, defined in `app/models/db_usage.py` and added by the `ALTER TABLE` list in `app/core/db.py`:

| Column | Source field |
|---|---|
| `effort` | record `effort` (`low` to `max`) |
| `speed` | `usage.speed` (`fast` when fast mode was active) |
| `service_tier` | `usage.service_tier` (`standard`, `priority`, `batch`) |
| `entrypoint`, `app_version` | record `entrypoint` (`cli`, `sdk-ts`, `claude-vscode`, ...) and `version` |
| `tokens_cache_create_1h`, `tokens_cache_create_5m` | `usage.cache_creation.ephemeral_*_input_tokens`; `tokens_cache_create` stays the total |
| `web_search_requests`, `web_fetch_requests` | `usage.server_tool_use` |
| `request_id` | record `requestId` (top level); `message.requestId` for the legacy shape |

Sidechain records also carry the subagent type. Claude Code sessions that run on Anthropic's cloud runner leave no local transcript; a server-side collector reads them instead, see [Claude cloud-runner sessions](../collection_logic.md#claude-cloud-runner-sessions).

## Pricing notes

The 1h cache-write portion bills at `cache_create_1h_per_mtok` (falling back to the 5m rate when none is seeded) instead of the 5m rate; this is why the TTL split is stored. See `app/services/cost_calculator.py`.

## macOS

- **Claude Code** usage comes from its project JSONL logs. Claude Desktop chat activity does not necessarily appear there, and ordinary Desktop Chat token usage is not collected.
- **Desktop cookie.** The sidecar reads the `sessionKey` for `claude.ai` from Desktop's `Cookies` store, using the `Claude Safe Storage` Keychain item, and forwards it through the normal credential pipeline. Desktop is listed before the browser stores, but every cookie found is sent as its own source (keyed by a fingerprint of its value), so if the server rejects the Desktop cookie it fails over to a browser cookie, and a new Desktop login arrives as a new source. Keychain results are cached in memory, a denied or timed-out lookup is not repeated until the sidecar restarts, and nothing is written to Desktop's login.
- **Desktop OAuth.** Described in Credentials. The server verifies the holder profile and readable quota before activating a discovered native OAuth source; OAuth sources are preferred over cookies at equal priority. Desktop and the CLI own renewal.
- **Browser sessions.** Chrome-family and Safari sessions for `claude.ai` and `platform.claude.com` are discovered separately and verified with their own APIs. Multiple eligible Console organizations appear in the pending-credentials dialog. An inaccessible store is never treated as logout; last-good sources are kept.
- **Quotas are not token events.** Desktop's `plan-usage-history.json` samples quota utilization, not tokens, and is not turned into events.
- **Cowork.** Session manifests under `~/Library/Application Support/Claude/local-agent-mode-sessions/` point to embedded `.claude/projects/**/*.jsonl` transcripts, read with the same parser and event ids as Claude Code (`scripts/sidecar_pkg/cowork_events.py`). All available history is eligible, independent of the CLI watermark. Per-transcript offsets, a fingerprint of the committed bytes and per-chunk digests live in `cowork-progress.json` beside the sidecar config. A rolling audit re-reads up to 8 MiB of committed chunks per scan, shared across transcripts, and replays a transcript whose consumed history changed (`scripts/sidecar_pkg/transcript_audit.py`). A larger output count can be sent from a later range and follows the streamed refresh rule above. Desktop Code normally writes ordinary project logs and is collected by the standard path.
- **Remote Cowork.** A remote Cowork session runs its model in Anthropic's cloud; the Mac's Cowork VM only runs its shell commands, so it leaves no transcript. The sidecar reads the session ids, with the account and organization UUIDs from the directory names and nothing else, from `local-agent-mode-sessions/<accountUuid>/<orgUuid>/remote-session-spaces.json` (`scripts/sidecar_pkg/cowork_remote.py`) and sends them with the first ingest batch as `claude_remote_sessions`. Anthropic's session lists leave these sessions out, so the server's [cloud collector](../claude-cloud-event-contract.md#51-finding-and-reading-sessions) fetches each id with the account's Claude Code login and reads it only when it is tagged `product:cowork-remote` (`ccs` when bound to a Mac, `anthropic_cloud` when started on the phone or the web). Sessions started on another device are not in that file; the collector also finds them hourly in the account's claude.ai conversation list, using the claude.ai cookie the web quota check already has. A remote Cowork session with no conversation row is not found.
- **Tray counters.** The tray separates the last successful server sync (including idle heartbeats) from the last successful data upload; metric and event counts belong to that upload, not to the process lifetime.
- **Opt out of Desktop access.** Set `RUNWAY_CLAUDE_DESKTOP_CREDENTIALS` to `0`, `false`, `off` or `no` in the sidecar environment to skip both Desktop OAuth and the Desktop cookie store (default on). Browser discovery and event collection continue. For a launchd-managed sidecar set it in `EnvironmentVariables`; a shell export does not reach a separately launched tray app.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "No data", all sources exhausted | Log in with `claude login` and run the sidecar on that machine, set `CLAUDE_SESSION_TOKEN` on the server, or log in to claude.ai in a browser the sidecar can read. |
| 401 Unauthorized | Start the sidecar with `--keep-alive` (or enable it in Fleet) so the login renews before it lapses; otherwise it renews the next time Claude Code runs. A protected macOS Keychain login (the normal case) is renewed only by Claude Code, not by keep-alive. After `invalid_grant`, run `claude auth login`. |
| Credential found but not attached | Its email matches no enabled account; assign it in Fleet. |
| Browser cookie decryption fails on macOS | Grant Keychain access for the browser's Safe Storage item, then restart the sidecar. |
| Console balance missing | Re-paste the `platform.claude.com` `sessionKey`; the claude.ai cookie does not work. |
| `make dev` shows no local login | The server reads no credential files; use `make dev-all`. |
| Sidecar cannot sync behind a proxy | The proxy must pass `/api/v1/fleet/config`, `/api/v1/fleet/credentials/manifest` and `/api/v1/fleet/ingest` ([example](../forward-auth.md#5-production-hardening-split-the-traefik-router)). |

## Related files

| File | Purpose |
|---|---|
| `app/services/collectors/anthropic.py` | Collector entry point and strategy table |
| `app/services/collectors/anthropic_oauth.py` | OAuth bearer strategy and refresh |
| `app/services/collectors/anthropic_web.py` | claude.ai web session strategy |
| `app/services/collectors/anthropic_console.py` | Console prepaid balance |
| `app/services/claude_console.py` | Console URL, headers, error type and balance parser, shared with verification |
| `app/services/collectors/anthropic_common.py` | Shared window names and card shaping |
| `app/services/collectors/oauth_base.py` | Shared OAuth token handling |
| `app/services/claude_cloud_collector.py` | Cloud-runner session collector |
| `scripts/sidecar.py` | Credential rules, statusline rule, event dispatch |
| `scripts/sidecar_pkg/event_extractors/anthropic.py` | Claude Code usage events |
| `scripts/sidecar_pkg/cowork_events.py` | Cowork transcript events |
| `scripts/sidecar_pkg/cowork_remote.py` | Remote Cowork session ids for the cloud collector |
| `scripts/sidecar_pkg/claude_code_keychain.py` | Claude Code Keychain read |
| `scripts/sidecar_pkg/claude_desktop.py` | Claude Desktop OAuth and cookie read |
| `scripts/sidecar_pkg/cookie_scan.py` | Browser cookie store discovery |
| `scripts/sidecar_pkg/macos_cookies.py` | macOS Chrome cookie decryption |
| `scripts/sidecar_pkg/safari_cookies.py` | Safari cookie decryption |
| `scripts/sidecar_pkg/anthropic_renewer.py` | Keep-alive renewer |
| `scripts/sidecar_pkg/claude_keychain_renewer.py` | Keychain write-back renewer |
| `scripts/sidecar_pkg/claude_renewal_lock.py` | Per-item renewal locking |
| `app/models/db_usage.py` | Per-message event columns |
