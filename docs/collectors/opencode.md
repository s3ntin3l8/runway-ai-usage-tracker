# OpenCode

**File:** `app/services/collectors/opencode.py`

Quota cards for the OpenCode Go subscription (server), plus per-message usage events and session names read from OpenCode's local database (sidecar).

## At a glance

- **Strategies** (in order): `api` (OpenCode API key, bearer) then `web` (console session cookies).
- **Cards:** up to three per account, all USD: `session` (5h rolling), `weekly` (7d) and `monthly` (30d). Default limits when the API omits one: $12 / $30 / $60.
- **Labels:** the bearer endpoint is `data_source: api`, the cookie endpoint is `web`. `input_source` is `config` (key or cookies pasted in Settings), `sidecar` (discovered locally) or `server` (environment variable).
- **Events:** the server also reads each account's console request log for per-account usage events, with the account's workspace API key (or console cookies); see [Usage events (console)](#usage-events-console).
- Strategy and label semantics: [collection_logic.md](../collection_logic.md) and [Card provenance labels](../collection_logic.md#card-provenance-labels).

## Credentials

Precedence for one account: a saved Settings value, then a sidecar-discovered credential, then a server environment variable. The server never reads another host's files.

| Source | Where | Runs in | Notes |
|---|---|---|---|
| CLI key | `~/.local/share/opencode/auth.json` or `~/.opencode/auth.json`, entry `opencode-go.key` | sidecar | Key shape `oc_sk_...`. |
| OpenCode v2 key | `credential` table in `opencode.db` | sidecar | v2 imports `auth.json` once and never reads it again; the sidecar reads the table in the legacy `auth.json` shape. |
| Environment | `OPENCODE_API_KEY` (preferred), `OPENCODE_GO_API_KEY` | sidecar or server | A server uses it for the default account. |
| Settings paste | Providers, opencode, `OpenCode API Key` | server | Stored encrypted in `provider_configs`; survives restarts. Create the key in the **workspace** (not at account level): both kinds give the quota card, but only a workspace key can also read the request log for per-account events. |
| Cookies | `auth` and `__Host-console_session` on `opencode.ai` | sidecar (browser) or Settings paste | Both are required; a multi-cookie paste is split. Without both the console returns 401. |
| Workspace id | The account's workspace field in Settings | server | Needed only when the cookie account has several Go workspaces. |

Other providers that read the same `auth.json` (openrouter, minimax, kimi_coding, ollama, xai, ...) are covered in their own docs; this page is the reference for how that file and the v2 database are discovered.

### Account identity

An `oc_sk_` key carries no account identity, so a discovered key is shown under **Fleet, Untagged Credentials** until it is assigned. The sidecar reports it under a key-scoped origin (`path:.../auth.json#<fingerprint>` or `env:OPENCODE_API_KEY#<fingerprint>`); only the fingerprint crosses the wire. A rotated key is a new origin and needs a new tag. Background: [Credential origins and operator tags](../architecture.md#credential-origins-and-operator-tags).

The sidecar resolves the account most-specific first:

| # | Tier | Meaning |
|---|---|---|
| 0 | `OPENCODE_ACCOUNT_LABEL` | Host-local, explicit; outranks every server-side hint. |
| 1 | Keyed origin tag | Operator tag on this exact credential. |
| 1b | Fingerprint hint | `provider:opencode#<fingerprint>` when the same key is pasted in Settings. |
| 2 | Legacy plain tag | A `path:...` tag from before origins were fingerprinted. It still resolves on any host with the same path and after a key rotation, so replace it with a tag on the keyed origin. |
| 3 | Provider-wide hint | `provider:opencode`, used only when the server has one account and the local state does not contradict it. |

The tier-3 check compares the key with the CLI's own record of the active `opencode-go` account: `account.json` next to the `auth.json` the key came from, or the `credential` table on v2. If a different key is active the hint is withheld and the credential stays untagged.

To assign a key: paste it in Providers, opencode (tier 1b on the next cycle); tag its origin in Fleet, Untagged Credentials; or set `OPENCODE_ACCOUNT_LABEL=<email>` on a host whose CLI key always belongs to one account.

### Browser account switches

A cookie tag stays on its machine-scoped origin after the browser signs in as someone else. After a successful `web` collection with sidecar cookies, the collector reads the member's `userId` from `orgs/current` and the server compares it with the one recorded for the source: a different member drops the tag and the source goes back to pending ([account-switch detection](../architecture.md#credential-origins-and-operator-tags)). With several workspaces the id is used only when a second workspace names the same member, so selecting another workspace is not mistaken for a switch. A failed lookup changes nothing. The API key strategy and cookies pasted in Settings are not watched.

## Endpoints

| Endpoint | Auth | Returns |
|---|---|---|
| `GET https://opencode.ai/zen/go/v1/usage` | bearer API key | `{usage: {rolling, weekly, monthly: {percent, status, resetsAt}}}` |
| `GET https://opencode.ai/console/api/orgs` | cookies | Workspaces `[{id, name}]` |
| `GET https://opencode.ai/console/api/go/status` | cookies plus `x-org-id` | `access.meters` with used and limit (micro-cents) and `resetsAt` |
| `GET https://opencode.ai/console/api/orgs/current` | bearer workspace key, or cookies plus `x-org-id` | The logged-in member (`userId`), plan and role |
| `GET https://opencode.ai/console/api/request-logs` | bearer workspace key, or cookies plus `x-org-id` | One page of the account's requests, newest first (see Usage events (console)) |

A cookie account with one Go workspace uses it automatically. With several, set the workspace id; the collector never guesses from list order. Window keys map to `window_type`: `fiveHour`/`rolling` is `session`, `week`/`weekly` is `weekly`, `month`/`monthly` is `monthly`.

## Usage events (sidecar)

The sidecar reads per-message events and session titles from `opencode.db` (read-only). It emits no quota cards from the database.

- **Location:** `~/.local/share/opencode/opencode.db` or `~/.opencode/opencode.db`. `OPENCODE_DB` (OpenCode's own override) wins when set: `~` expands, a relative path is under `~/.local/share/opencode`, and a missing target means no ingest rather than falling back.
- **Schema:** v2 is detected by the `session_v2` table (an empty `session_message` alone is not the signal); v2 migrates in place and leaves the v1 tables frozen.

| | v1 | v2 |
|---|---|---|
| Messages | `message`, `data.role = 'assistant'` | `session_message`, `type` in (`assistant`, `compaction`) |
| Model and provider | `data.modelID`, `data.providerID` | `data.model.id`, `data.model.providerID` |
| Effort | `data.variant` | `data.model.variant` (`default` means none) |
| Working directory | `data.path.cwd` | `session_v2.directory` |

- **Event id:** the message row id, so ids and watermarks survive the v1 to v2 migration without re-ingest.
- **Streaming rows:** a v2 row with no completion or error time (or a running compaction) is held back, with everything after it, until it settles. After an hour it is treated as abandoned (crashed process) and skipped. A compaction with no cost and no tokens yields no event.
- **Provider id:** OpenCode's `providerID` maps to a Runway provider: `opencode-go` to `opencode`, `opencode` to `opencode-free`, `opencode-zen`, `open-design-byok` to `opencode-byok`, `openrouter` to `opencode-openrouter`, `ollama-cloud` to `opencode-ollama`, any other id to `opencode-<id>`. A backend Runway collects directly (for example xai) is retagged onto that provider, and a gateway-tagged message with an OpenRouter-only model id folds onto `openrouter`.
- **Session names:** the sidecar reads `session_v2.title` (v2, which wins even when blank) or `session.title` (v1) for sessions that have assistant messages. See [Session names from the sidecar](../collection_logic.md#session-names).
- **Repair:** `scripts/reclassify_opencode_providers.py` re-applies the provider mapping to already ingested events and reads both layouts.

## Usage events (console)

An account with a workspace API key (or console cookies) also reads its own request log, which lists every Go request made with that account whatever client sent it (Hermes, the OpenCode CLI). That is the only exact per-account attribution when one host pools several keys, because neither Hermes nor OpenCode records which key served a call.

- **Collector:** `app/services/opencode_console_events.py`, a background loop in the server (`OPENCODE_CONSOLE_EVENTS_ENABLED`, default on; `OPENCODE_CONSOLE_EVENTS_INTERVAL_SECONDS`, default 300). It runs for each live `opencode` account that holds a credential the console accepts and does nothing for one without.
- **Credential:** the account's `oc_sk_` API key is tried first (`Authorization: Bearer`). A key created in the *workspace* names its own workspace and reads the log with no workspace id and no cookies (`request-logs` and `orgs/current` answer 200). A key created at *account* level still works for the quota (`zen/go/v1/usage` answers 200) but is refused by the log routes (403, `Forbidden`), and the collector then falls back to the console cookies (`auth` and `__Host-console_session`), which need the workspace: the saved one, else the only one with a Go plan (with several and none saved the cycle stops as `workspace_ambiguous`). A server error on the key does not trigger the fallback. A refused key is logged at info level (`key refused`), so an account-level key that is silently ignored is visible.
- **Scope:** only the logged-in member's requests (`userID` from `orgs/current`), so a team workspace does not credit other members to this account. An answer without a member stops the cycle (`member_unknown`).
- **Paging:** `limit` is at most 100, `cursor` is the previous page's `nextCursor`, and the log keeps 30 days. One read stops after 300 pages (30,000 requests); a backfill step passes `until` to read below what is already covered. Later cycles read from the newest request seen minus a 10 minute overlap, so a request that was still running is picked up once it finishes (one unfinished for over an hour is treated as abandoned). A request is read twice harmlessly: the event id is `opencode-console|<requestID>`.
- **Restart point:** the console owns a request only from the period it covers; before that the sidecar's copy is already stored under another id and reading the request again would count it twice. The first cycle of an account with no stored Go-tier sidecar events reads all 30 days (its Hermes events were held, not stored). The first cycle of an account that already holds some reads from now on. Older held events stay in Unassigned usage for manual assignment. The older *stored* history stays as the sidecar reported it, and for a pooled key it can sit on the wrong account (before #1564 every Hermes event was stamped on the one account the host reported). Reconcile it with the Data Health fixer `opencode_console_overlap`: it sets `backfill_from_ms` on the account's state (oldest replaceable row, at most 30 days back) and deletes nothing. Each following good cycle then reads the requests older than `covered_since_ms` back towards that point (the endpoint's `until` parameter), at most 30,000 per step (one step per cycle), and after the console's copy is stored deletes that account's sidecar Go-tier rows of the stretch just covered (never Zen, console or other accounts' rows), lowers `covered_since_ms` and rebuilds rollups and windows. The flag stays until the target is reached. A failing step deletes nothing and keeps the flag. A first read of an account that hits the page cap schedules the same backfill for the rest. Held events are retired by the normal rule once every account covers their time. Events older than the 30-day retention stay as stored.
- **Hole:** when an account fails (session or key refused, API error, no credential) the sidecar's events for it flow again at once. On recovery the console resumes from its last mark but skips the stretch from the failure to the recovery (after a pause of over two days, from the end of the freshness window), which stays with the sidecar. Every hole is remembered (`holes_json`) until it is older than the 30-day retention, so a later failure does not make an earlier stretch look covered.
- **Mapping:** `startedAt` and `finishedAt` become the event time and latency, `cost` the cost, the token fields the token counts, `sessionID` the session id (for Hermes a hash of its conversation scope, not its session id), `reasoningEffort` the effort and `userAgent` the source app. A request whose outcome is not `succeeded` becomes an `error` event without tokens or cost. Events carry `account_source="console"` and the source id `opencode-console`, which no sidecar may claim.
- **Same requests as the sidecar:** while every enabled OpenCode account reads cleanly from the console (the last cycle succeeded in the last two days), the ingestor drops the sidecar's Go-tier `opencode` events (no tier, or `raw_provider_id` of `opencode-go`; the Hermes extractor stamps the tier it billed to, so Zen calls are kept — an older sidecar that does not stamp it is treated as Go) that fall inside the covered window, and retires held copies from the Unassigned queue. An event naming an account is dropped once that account is covered. An account that loses its credential or fails to read stops superseding at once. An event with no account (Hermes) is dropped only when every enabled account is covered, because until then it could belong to one that is not. A failing account, or one with no usable credential, keeps its sidecar events flowing. Session titles are unaffected.
- **State:** `opencode_console_state` holds each account's watermark, covered window, scheduled backfill and last outcome (`ok`, `truncated`, `no_credentials`, `session_invalid`, `api_error`, `api_unavailable`, `error`, `state_unavailable`, `workspace_ambiguous`, `no_workspace`, `member_unknown`).

## Troubleshooting

| Symptom | Fix |
|---|---|
| Error card "OpenCode session expired" | Key missing or rejected, or cookies missing or stale. Paste a fresh `oc_sk_` key in Providers, opencode, or make `auth.json` readable by the sidecar. |
| Error card "no workspace found" | The cookie account has no Go workspace; check the console login. |
| Error card "Set the OpenCode workspace ID" | Several Go workspaces; enter the id in the account settings. |
| Error card "usage API unreachable" | Transient; retried next cycle. |
| Key appears under Untagged Credentials | Assign it as described under Account identity. |
| Key tagged but lands on the wrong account | A legacy plain tag is still in force; tag the keyed origin and delete the legacy row under Fleet, Credential mappings. |
| Events for a second account stay Unassigned | Paste a workspace-level API key (or that account's console cookies) in Providers, opencode; the console collector then supplies its events and retires the held ones. |
| No events on a v2 host | Check `OPENCODE_DB` and that the sidecar can read `opencode.db`; a stuck streaming row holds later rows back for up to an hour. |

## Related files

| File | Purpose |
|---|---|
| `app/services/collectors/opencode.py` | Quota collector |
| `scripts/sidecar.py` | Credential rules, account resolution, event and session-name dispatch |
| `scripts/sidecar_pkg/opencode_credentials.py` | v2 `credential` table reader and key binding |
| `scripts/sidecar_pkg/event_extractors/opencode.py` | Usage events and session titles |
| `scripts/reclassify_opencode_providers.py` | Provider reclassification of ingested events |
| `app/core/registry.json` (`providers.opencode`) | Credential rules and UI help text |
