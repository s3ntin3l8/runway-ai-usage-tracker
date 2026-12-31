# Collection Logic

How a provider's response becomes a card, how cards from several producers are
reconciled, and how per-message events get their project and session labels.

## Overview

Two producers feed the dashboard:

- **Server collectors** call provider APIs and web endpoints on a poll
  interval and produce **cards** (quota gauges).
- **Sidecars** read what only a workstation can see — logs, CLI caches, browser
  cookies, keychains — and push **usage events** (and, where needed, cards) to
  `POST /api/v1/fleet/ingest`.

A card carries the authoritative quota gauge (`pct_used`, `limit_value`,
`reset_at`). Per-model and per-sidecar splits are derived on demand from
`usage_events`. See the [data model](architecture.md#data-model) for the full
event flow.

## Card provenance labels

Every card carries two labels, rendered raw on the credential rows as
`data_source / input_source` (for example `api / config`).

**`data_source`: how the data was obtained**

| Value | Meaning |
|---|---|
| `api` | An official API or OAuth endpoint. The most reliable source. |
| `web` | A web endpoint called with a session cookie or scraped. More detail, but it breaks when the site changes. |
| `local` | A local log, CLI output or application database. **Never emitted by a server collector** — a `local` card reached the server because a sidecar pushed it. |
| `error` | The card reports a failure instead of a quota. |
| `lsp` | A legacy value. No shipped collector emits it, but ingest still recognises it as the one exception to the rule that a sidecar may not push percentage-quota cards: quota cards come from server API collectors, and a sidecar quota card with any other `data_source` is dropped at ingest. |

**`input_source`: where the credential came from**

| Value | Meaning |
|---|---|
| `config` | Entered in Settings and stored in the database. |
| `server` | Found by the server process itself: an environment variable, `.env`, or Runway's own `github_oauth.json`. |
| `sidecar` | Forwarded by a sidecar (host logs, browser cookies, CLI logins, keychains). |

## Current-card reconciliation

`LatestUsage` is the live card view. Each producer reports complete provider
snapshots independently: server collectors reconcile after a fresh complete
response, and sidecars include `completed_providers` with each ingest cycle.
Cards omitted from a complete snapshot are removed from that producer's live
contribution; snapshots from cached, skipped, failed or partial cycles remove
nothing. A server collector also reports a partial snapshot when a request that
can leave a card out of the result failed, even though other cards were read. A
failure marks retained last-good cards stale after an hour. A
per-source contribution table lets one producer reconcile without removing
another producer's card for the same provider and account. Server-side accounts
that disappear from the active collector set are treated like skipped
collections: their last-good contributions age to stale after the same grace
period instead of being mistaken for an empty snapshot.

When several sources report the same slot, a fresh server contribution wins and
the slot's `sidecar_id` is materialised as `local`; otherwise the freshest
healthy sidecar owns it. If every contribution is stale, the most recently
updated source owns it.

`BaseCollector.complete_snapshot(result)` defaults to `False`. A collector opts
in with `COMPLETE_SNAPSHOT = True` only when it emits full provider snapshots;
one whose completeness depends on the result overrides the method. A valid empty
result must use `successful_empty_result`, so only a provider-confirmed empty
snapshot can retire old cards. Reconciliation changes only the live view;
`quota_snapshots` and `usage_events` keep their history.

## Strategies and the collection pipeline

A collector declares an ordered list of **strategies**. There are two buckets,
derived from each strategy's options:

| Bucket | Declared as | Behaviour |
|---|---|---|
| **primary** | anything without `{"enrich": True}` | Produces the card. The **first** primary strategy that does not return an error card wins; the rest are not run. |
| **enrichment** | `{"enrich": True}` | Runs after a primary strategy succeeded and merges token and message breakdowns into its card. Never a fallback for missing quota data. |

There is no global ranking of `api` over `web` over `local`; the declaration
order within one collector is the priority. A strategy returns a list of card
dicts, or a list holding one error card.

A user can switch strategies off per account. A stored `NULL` means the
defaults; an empty list, or one that switches every strategy off, means collect
nothing: no request is made, the outcome is `skipped`, and existing cards stay.

`BaseCollector.collect()` runs two phases:

1. **Primary.** Run the primary strategies in order; the first success wins. If
   all errored, the highest-priority error card is returned (or the collector's
   own error handler runs).
2. **Enrichment.** Only after a primary success, run the enrichment strategies
   and merge each successful result via `_enrich_results()`. A failing
   enrichment is skipped; it never discards the primary result.

`_enrich_results()` matches an enrichment to a primary card by `(service_name,
variant, window_type, model_id)`, falling back to less specific keys (an
enrichment with `model_id=None` acts as an aggregate fallback). On a match it
**overwrites** `token_usage`, `by_model` and `msgs`, then re-derives `pct_used`
from the primary card's own `used_value` / `limit_value`, so enrichment can
never change the quota percentage.

> No shipped collector declares an enrichment strategy. The mechanism exists in
> the base class, but per-message breakdowns reach the dashboard as **sidecar
> usage events**.

**Rate limiting** is per collector, in `SmartCollector`: a `429` puts the
provider into a backoff state and the collector is skipped until it ends. There
is no generic "fall through to the web strategy on 429" rule.

For an account with stored credential sources, `SmartCollector` is reset before
each source attempt, so the poll interval and the `429` backoff are kept beside
it (`app/services/source_memory.py`). A poll inside the interval returns the last
publication without trying a source. A rate-limited source waits out its
`Retry-After` while the others can still be tried. A manual collect or reset, or
a changed credential, fetches at once.

The poller's dormancy check counts only accounts whose collection was `complete`
or `partial` that cycle; cached cards say nothing about activity.

The sidecar is not a strategy. It is a separate producer and never competes with
a server strategy for the same card; reconciliation above decides which
contribution a slot shows.

### Per-collector strategies

All server strategies run in the server and only do `api` / `web`.

| Collector | Strategies |
|---|---|
| Anthropic | oauth, web |
| Anthropic Console | web |
| Antigravity, Gemini, xAI | api |
| ChatGPT | web |
| Kimi Coding, Ollama, OpenCode | api, web |
| DeepSeek, GitHub, Kimi API, Kimi K2, MiniMax, OpenRouter, zAI | implement the abstract primary / fallback path instead of a `STRATEGIES` dict |

### MiniMax credentials

The MiniMax collector accepts two kinds of credential: the platform API secret
(`sk-…`) and the MiniMax Code app's OAuth token (`mmoat_…`). Each host accepts
only its own, and sending the wrong kind comes back as **HTTP 200** with
`base_resp.status_code` 1004 "login fail", so the failure is visible only in the
body. The collector reports it as an **error card**, not an empty plan: it
reports complete snapshots, so a healthy-looking "No active plan" card would
retire the user's real rows. The kind is read from the `mmoat_` prefix, so a
token pasted into Settings is still routed to the host that accepts it.

The app's auth store keeps one record per build and region, each with its own
expiry. Server and sidecar both pick the record whose expiry is still in the
future, and the token and expiry come from the *same* record.

### MiniMax Code pricing: no free/paid signal

MiniMax Code events carry no cost, so the server prices them against the
pay-as-you-go API rates (the MiniMax block in `app/services/pricing_seed_rows/minimax.py`).
The result is a **notional** figure — what the usage would have cost on the API
— not an amount billed. The app's runtime ledger has no free/paid flag: its cost
column is always 0, usage rows have no model, and no catalog, pricing or billing
table sits beside them. So "is this model free?" cannot be answered from the
source.

- A model covered by a plan is not a free model. A non-zero cost for
  MiniMax-M3.1-Flash is the API-equivalent convention, not a pricing error.
- A real free model prices at $0 automatically: the cost calculator treats a
  `-free` / `:free` / `/free` model id as free, and the extractor only strips the
  `minimax/` prefix, so such a suffix survives.

## Token buckets

The token fields of a usage event are **disjoint**: `tokens_input`,
`tokens_output`, `tokens_cache_read`, `tokens_cache_create` and
`tokens_reasoning` never count the same token twice. Totals are their sum, and
the server prices reasoning at the output rate *on top of* output
(`cost_calculator`). An extractor whose source counts reasoning inside output
subtracts it (`max(output - reasoning, 0)`).

| Source | Reasoning inside the source's output? | Evidence |
|---|---|---|
| Codex | Yes, subtracted | `total_tokens = input_tokens + output_tokens` |
| Grok (xAI CLI) | Yes, subtracted | `event_extractors/xai.py` |
| Grok cloud ledger | No separate reasoning meter | prompt, completion, cached and cache-write meters are disjoint (`xai_cloud_events.py`) |
| OpenCode console log | Yes, subtracted (a row with more reasoning than output is left unchanged, as already disjoint) | billed `cost` matches the list rates with output counted once (`opencode_console_events.py`) |
| Hermes | Yes, subtracted | `agent/usage_pricing.py` keeps the provider's output count; its Gemini adapter adds thoughts into it |
| MiniMax Code | Yes, subtracted | ledger `totalTokens` is input + output + cache; reasoning is zero so far |
| OpenCode (local database) | No, copied | `tokens.total` = input + output + reasoning + cache |
| Gemini CLI | No, copied | `tokens.total` = input + output + thoughts + tool |

Events stored before an extractor was corrected keep the old buckets (a
duplicate push never rewrites them) until the Data Health
[`reasoning_double_count`](data-health.md#the-checks) repair runs. The corrected
extractors send `reasoning_split: true` so their events are never lowered again.

## Project labels

Events carry a working directory (`cwd`), `git_branch` and tool names. The
server derives a **project label** in `EventIngestor` and indexes it, which
powers the Sessions project column and the Top Projects / Top Tools rankings.
Events also carry the **client app** that made the call (`source_app`:
`opencode`, `claude_code`, `minimax_code`, …), which is not the provider the
request was billed to — several apps share one provider. `source_app` survives
a canonical-provider retag, so "which app spent the quota" stays answerable.
Rows written before the column existed show the provider id under the app label
until newer events separate them. OpenCode events also carry the gateway tag as
`raw_provider_id` when the sidecar forwards it.

**Which label a session gets**, in order:

1. **`project_ref`** — the git repository name the sidecar resolved for the
   `cwd`. The remote URL never leaves the client, because it can carry
   credentials. Two checkouts of one repository group together.
2. **The repository the directory reported before** — for an event without a
   `project_ref` (a failed lookup, a worktree already deleted), the name its `cwd`,
   or the main checkout of its worktree, reported most recently on the same host
   (`KnownRepositories` in `app/services/maintenance/known_repositories.py`).
3. **The `cwd` fallback** — the last path segment, in either separator form
   (a client path like `D:\Projects\repo` is labelled correctly on a Linux
   server). For a worktree whose repository can no longer be resolved, the path
   is cut at the first worktree directory, so `<repo>/.wt/<slug>/app` is
   labelled `<repo>`.

**Worktree directories.** The built-in containers are `.claude`, `.wt`,
`.worktrees`, `.worktree` and `.mullion-worktrees` (`WORKTREE_CONTAINERS` in
`app/services/project_label.py`); a bare `worktrees` folder is deliberately not
one. Operators can add more under Settings → System → Project labels
(`worktree_patterns`: up to 20 entries of at most 64 characters, one directory
name, `*` the only wildcard, matched against whole segments, case-insensitive).
Patterns add to the built-ins, never replace them. The path is scanned left to
right and acted on at the first worktree directory:

- a **container** pattern (every built-in, and any pattern not starting with
  `*`, like `wt-*`) is cut off with everything after it;
- a **sibling** pattern (starts with `*` and a literal suffix, like `*-wt`)
  names a folder kept beside the repository: the path is cut after that segment
  and the suffix stripped, so `/home/u/repo-wt/<slug>/app` is labelled `repo`.

**A session that moved into a worktree.** A session is labelled from its
shallowest `cwd`. If it has no `project_ref` and one of its `cwd`s runs through a
worktree directory, the label comes from that worktree — but only when the
repository it holds lies inside the session's shallowest directory, which is
what distinguishes a parent folder from a different repository the session
merely touched.

Rows stored under an older rule are relabelled by the `worktree_project_labels`
Data Health check, which prefers a session's `project_ref` over its `cwd`. A
session that reported none takes the repository its root directory reported in any
other session (same host) before falling back to the folder's name. That is the
mapping `inconsistent_project_labels` uses, so the two repairs never undo each other.

When a directory reports a repository for the first time, or a new name after a
rename, the ingestor runs those two repairs for that directory right after the
batch, in small commits of their own. Older rows that reported no repository move
onto the new name; a row that reported one keeps it. Rows in a plain subfolder follow
only when their label is that directory's folder name (`repo-folder/web` labelled
`repo-folder`): the label then says which parent they belong to. A row labelled with its
own subfolder's name (`web`) stays, since the parent can be another repository. The run
is best-effort: what it misses stays a Data Health finding.

**Claude Code side calls** (`otel|…` events: titles, summaries, suggestions) name a
session but no `cwd`. At the end of each ingest batch they take the label their
session carried at that time — the last labelled event at or before the call, else
the first after it — also when the transcript arrives later than the call
(`app/services/maintenance/side_call_labels.py`). A session without a labelled event
leaves them unlabelled.

### Which events get a `project_ref`

The sidecar resolves the repository of each event's `cwd` once per cycle
(`scripts/sidecar_pkg/git_identity.py`) with `git rev-parse --show-toplevel` and
`remote.origin.url`. Answers are kept in the sidecar's `git-identity.json`
(successes only, bounded, oldest dropped first), so a directory resolved once
keeps its name after the worktree is deleted or the sidecar restarts.
On Windows the sidecar first rewrites each `cwd` to the folder's on-disk casing
(`canonical_path_case`), so one folder logged as `D:\Projects\Repo` and
`D:\projects\repo` gets one label. A junction, symlink, subst drive or 8.3 name
keeps the spelling the client logged; POSIX paths are never touched.

Events that cannot get one:

- **Deleted worktrees and clones first seen after deletion** (backfilled history).
  Nothing is guessed from the path, because a parent can belong to another
  repository.
- **Directories outside any repository.** Not remembered, so a directory that
  becomes a repository later is picked up.
- **Antigravity generated worktrees** (`<agy home>/.system_generated/worktrees/<id>`),
  which carry no name and are removed by agy.
- **Another host's paths.** A sidecar resolves only its own filesystem.
- **Events without a working directory**: Claude cowork sessions. The cloud
  collector sets its own `project_ref`.
- **No `git` on the sidecar's PATH**, or a lookup that fails or exceeds 3 s.
  These are not persisted, so the next cycle retries. The server labels such an
  event with the repository its directory reported before.

## Session names

A session name is a title a tool shows for a session. Sidecars send them in
`IngestRequest.session_names` (`{provider_id, session_id, source_app, name,
kind}`, `kind` is `agent` or `generated`) and the server stores them in
`session_names`. A name is free text and is never logged.

A sidecar extractor registers a `collect(out)` function in
`scripts/sidecar.py::_SESSION_NAME_COLLECTORS` under its provider id; it runs
once per cycle after that provider's events and must use the same `provider_id`
as those events. `run_collection` returns only names that changed since the last
accepted push (at most 2000 per push, the server's cap), and they ride the first
batch. The sent hashes are saved only once that batch was accepted
(`names_upserted` present, no `names_error`), so a failed or queued push sends
them again. The offline queue file holds names in clear text, like it holds
working directories; the state file holds only hashes.

| Tool | Provider / app | Kind | Source |
|---|---|---|---|
| Claude Code | `anthropic` / `claude_code` | `agent` and `generated` | `agent-name` and `ai-title` records in `~/.claude/projects` transcripts. Cowork transcripts are not covered. |
| opencode | per event provider / `opencode` | `generated` | `session.title` (`session_v2.title` after migration) |
| Hermes | per event provider / `hermes` | `generated` | `sessions.title` in every Hermes `state.db`; a blank title yields no name |
| MiniMax Code | `minimax` / `minimax_code` | `generated` | `local_runtime_sessions.title`; child background sessions are skipped |
| Codex | `chatgpt` / `codex` | `agent` | `threads.name` in `state_*.sqlite`, else `session_index.jsonl` |
| Antigravity (agy) | `antigravity` / `antigravity` | `generated` | `title` in `conversation_summaries.db` |

Conversation content is never read for names: Codex's `title`, `preview` and
`first_user_message`, agy's `preview`, and subagent nicknames are all ignored.

## Claude cloud-runner sessions

Claude Code sessions that run on Anthropic's cloud runner leave no local
transcript, so a server-side collector
(`app/services/claude_cloud_collector.py`) reads their history. The rules are
specified in [the cloud event contract](claude-cloud-event-contract.md); the wire
facts behind them are in
[the source-shape evidence](evidence/acceptance/claude-cloud-source-shape-20261029.md).

- **Enabling.** On by default; switch it off in Settings → Providers → Claude or
  with `CLAUDE_CLOUD_COLLECTOR_ENABLED=false`. Turning it off stops new
  collection; written events stay. It reads cloud-runner sessions only
  (`environment_kind == anthropic_cloud`), never local files, and needs one
  eligible Claude Code OAuth login already held by the server (read-only, no
  refresh). With no login a cycle does nothing and logs nothing; with an
  ineligible one it logs `outcome=source_ineligible` and makes no request. It
  first runs about two minutes after start, then every
  `CLAUDE_CLOUD_COLLECTOR_INTERVAL_SECONDS` (default 1800), sooner while work is
  left.
- **Which sessions.** `GET /v1/code/sessions` is listed page by page; the API
  omits `next_cursor` on the last page, which counts as the end, and a declared
  `has_more` that disagrees with the cursor fails the cycle as
  `unsupported_contract`. Only `anthropic_cloud` rows count — `bridge` rows are
  local sessions mirrored to claude.ai. A session is re-read when its
  `last_event_at` moved.
- **What is written.** The session history goes through `claude_cloud_events`:
  one **message event** per assistant message (model, time, tools, subagent,
  input and cache tokens with the 1h/5m write split, project, branch) and, when a
  `result` record closes a turn, one **remainder event** per model for what its
  cumulative `modelUsage` reports beyond those messages. Events carry
  `sidecar_id` `server`, `entrypoint` `cloud` and a digest as `session_id`; ids
  derive from the history, so a replay is a duplicate, never a second event. The
  API's `costUSD` is not used: Runway prices the tokens itself.
- **Session names.** The list row's `title` is stored as the session's name
  (kind `generated`) on every list pass, including sessions not re-read. A failed
  names write is noted on the cycle and does not fail the usage sync.
- **Resuming.** Each session has a checkpoint with its last closed turn, the
  encrypted cursor of the page holding it, and the reducer state. A cursor the
  API rejects falls back to reading from the start. Events are committed before
  the checkpoint moves. Messages after the last result are emitted once the
  session has been quiet for an hour, without a remainder.
- **Budgets.** At most 40 history pages and 200 requests per cycle. A session
  that could not close a turn gets a larger page budget next time; a turn longer
  than the request cap is skipped (`stalled_turn_skipped`) until the session
  changes. While work is left the next cycle runs after 120 s; that pace is
  capped at `MAX_UNREAD_CATCH_UPS` (3) consecutive cycles that read nothing.
- **Health.** Each cycle upserts one `claude_cloud_collector_state` row per
  account. `GET /api/v1/system/status` reports it as `claude_cloud`, and Settings
  flags an account unhealthy after 3 failed cycles in a row or no cycle for 3
  intervals.
- **Migration.** While events of the first (coarse) collector exist
  (`cloud:<digest>:<n>` ids) the cycle writes nothing and reports
  `migration_required`; the `cloud_coarse_events` Data Health fix removes them.
- **Known limits.** Message counts in rollups, top models and history run high
  for cloud sessions (remainders are separate rows; the sessions view and top
  sessions and projects collapse them). A remainder's cache-write TTL split is an
  estimate and per-message output is a lower bound. There is no cross-source
  de-duplication against local transcripts.

## Grok cloud usage events (unified login)

Grok Build and Grok Bot requests made with a unified (Cursor-issued) Grok login leave no local token record, so a server-side collector (`app/services/xai_cloud_events.py`) reads the account's requests from Cursor's dashboard billing-items API with the sidecar-forwarded `xai_access` token. Details and mapping are in [the xAI collector page](collectors/xai.md#usage-events-cloud).

- **Enabling.** On by default with `XAI_CLOUD_EVENTS_ENABLED`; a no-op for an account without a Cursor-issued login. It first runs shortly after start, then every `XAI_CLOUD_EVENTS_INTERVAL_SECONDS` (default 300).
- **Events.** Each billing item with token meters becomes one event with id `xai-cloud|<billingItemId>`, `account_source` `cloud`, sidecar id `xai-cloud` (reserved; a sidecar cannot claim it) and source app `grok_build`, `grok_bot` or `xai_cloud`. Effort suffixes are moved to `effort`, `-fast` stays in the model id. A positive USD `pricing.contracted` is kept as reported cost; included/free items are priced from the seeded xAI/Grok Build rows, and models with no published token rate remain unpriced.
- **Windows and backfill.** The endpoint allows at most 31 days per query and keeps about 90 days, so a cycle reads 30-day chunks newest first, up to 100 pages. A first read that hits the cap sets `backfill_from_ms` and later cycles read the older stretch in capped steps. An ongoing read that hits the cap records its unread stretch in `pending_gaps_json` (not as a hole: the sidecar copies there were already superseded) and later cycles read it in capped steps, replacing any sidecar rows in the stretch. An account with stored unified-login sidecar events starts covering from now; one with none reads the full 90 days.
- **Superseding the sidecar.** While an account's cloud read is healthy and fresh (two days), the ingestor drops its sidecar `xai_cli` events from the unified login (`credential_origin` scheme `file:`) inside the covered window, and a backfill or pending-gap step deletes the sidecar rows of the stretch it replaces after storing the cloud copy. A healthy commit also retires held pending unified copies inside the covered window. Direct xAI login events (`path:`) and other clients are never superseded. A failure stops superseding at once; on recovery the skipped interval is remembered as a hole (starting at the failure, or at the freshness lapse if the collector had been paused) and stays with the sidecar.
- **State.** `xai_cloud_state` stores each account's watermark, covered window, holes, scheduled backfill and last outcome (`ok`, `truncated`, `no_credentials`, `session_invalid`, `account_mismatch`, `identity_unknown`, `api_error`, `api_unavailable`, `error`, `state_unavailable`).

### Bridge-session spot check

`scripts/check_bridge_sessions.py` compares the usage block of `bridge` list rows
with the sums of the same session's local events (`app/services/claude_cloud_bridge_check.py`).
It is a counts-only check that writes no events. By default it reads rows from a
JSON file (`--rows`); `--live --yes-call-provider` fetches them itself, read-only,
and exits 3 with `source_unavailable` without an eligible login. Input, cache
read and cache write are compared (an unknown value is never a mismatch); output
is excluded because the cloud's assistant `output_tokens` are placeholders. A
small positive input difference is expected — the side model's input is missing
from local transcripts — while cache counters should match exactly. Most bridge
rows carry no usage block, so this is a spot check, not coverage.

### Side-model calls local transcripts omit

Claude Code makes model calls of its own (summaries, compaction, prompt suggestions,
hook prompts, session titles) that its transcripts never record. A week of Claude
Code's OpenTelemetry `api_request` events against the extractor's output found these
calls cost about 5% of the matched spend, mostly on the main models; the Haiku title
calls were under 1% of that. Local scraping of the main loop itself agreed on every
token field. Details and numbers:
[`docs/evidence/acceptance/claude-otel-scrape-check-1073.md`](evidence/acceptance/claude-otel-scrape-check-1073.md).
The advisor tool is a second gap: its sub-inference runs on its own model and appears
in `message.usage.iterations` as `advisor_message` entries, not in the top-level usage
the extractor reads, so local totals are low by about another 9% of spend. Until those
are extracted from the transcripts and the side calls are captured from telemetry,
local totals are low by these shares.

The sidecar closes the side-call gap with a receiver for Claude Code's OpenTelemetry
log events (`scripts/sidecar_pkg/otel_receiver.py`). It listens on `127.0.0.1:4318`
only, accepts OTLP HTTP/JSON at `POST /v1/logs`, and keeps `api_request` events whose
`query_source` is not `repl_main_thread`, `sdk` or `agent:*`: the main loop (`sdk` is the
main loop of a session driven through the SDK, which Claude Desktop's local Code sessions
are) and agent calls come from the transcripts, everything else (including a `query_source` not seen before) is
captured. Only an allow-list of attributes (model, token counts, `request_id`,
`query_source`, `speed`, `effort`, session id, timestamp) is read; cost and all user,
account and organisation fields are dropped while parsing, and the server prices the
event from its tokens. Events are stored as `otel|<request_id>`, queued in a bounded
in-memory queue (the oldest are dropped past the cap) and pushed with the next cycle's
Claude events, under the account of the Claude logs. With several login directories
(`CLAUDE_CONFIG_DIR`, the Fleet setting) that hold different accounts, a call goes to
the directory holding its session's transcript, else it is sent as `default`; the
reported identity for the provider is then the best-resolved directory's, custom
directories first. Only sessions that were started with telemetry enabled are covered. If
the port is taken the sidecar logs one warning and runs without the receiver.

Telemetry export is off by default and is an explicit opt-in in **Settings → System**
(fleet-wide default) or per sidecar in **Fleet → Sidecar settings** (`Claude Code
telemetry`). When turned on, the sidecar writes a one-time backup
(`settings.json.runway.bak`) before its first change and ensures these keys exist in the
`env` object of `~/.claude/settings.json` (creating the file or object if missing,
preserving existing keys and indentation):

- `CLAUDE_CODE_ENABLE_TELEMETRY="1"`
- `OTEL_LOGS_EXPORTER="otlp"`
- `OTEL_METRICS_EXPORTER="none"`
- `OTEL_EXPORTER_OTLP_PROTOCOL="http/json"`
- `OTEL_EXPORTER_OTLP_ENDPOINT="http://127.0.0.1:4318"`
- `OTEL_LOGS_EXPORT_INTERVAL="5000"`

If any of those keys already has a different value, the sidecar leaves the file untouched,
logs one warning, and reports `conflict` in its status. Turning the setting off removes
only the keys the sidecar added (recorded in its own state file,
`claude-telemetry-state.json`) and removes the `env` object only if the sidecar created it
and it is now empty; keys the user had before stay. Coverage is limited to sessions
started after the setting is applied and to machines where a sidecar with the setting
enabled is running. Windows and macOS use the same `~/.claude/settings.json` path under
the user's home directory.

## Fixed-layout registry rules

A rule's `mapping` in `app/core/registry.json` normally tells the reader which
source key to copy to which credential key. A rule marked `"fixed_layout": true`
(only `claude_desktop_oauth`) does not work that way: its decoder,
`scripts/sidecar_pkg/claude_desktop.py::read_oauth_candidates`, understands two
verified cache layouts and hard-codes what it emits.

- The mapping's **values** are the decoder's emitted keys (`EMITTED_KEYS`). The
  registry-to-ingest consistency checks read them, and a unit test fails if the
  two differ.
- The **source-side keys** are descriptive only. Editing them changes nothing.
- Each candidate also carries the `oauth_read_only` marker, which no rule maps.
  A refresh token is never emitted.

The flag stays in `registry.json`: `scripts/gen_sidecar_registry.py` strips it
from the sidecar's baked copy and rejects it on any other rule type.

## Expiry units

A credential's expiry may be published in seconds, milliseconds, microseconds or
nanoseconds. The reader takes the unit from the **magnitude** of the number, not
from the rule, because the registry maps an expiry field by name
(`expiry_date`) without saying which unit it carries.

| The raw value is | Read as | Divide by |
|---|---|---|
| `>= 1e17` | nanoseconds | 1e9 |
| `>= 1e14` | microseconds | 1e6 |
| `>= 1e11` | milliseconds | 1e3 |
| anything smaller | seconds | — |

A 2026 epoch is about 1.8e9 s, 1.8e12 ms, 1.8e15 µs or 1.8e18 ns, so each
threshold sits clear of the next. A value that is not a number, not a plausible
expiry (past the last second of year 9999), `nan` or an infinity reads as **no
expiry claim** — never as fresh — so an unknown expiry cannot beat a record that
states one in the largest-expiry picker.

Both sides implement the same rule, and
`tests/unit/test_mapping_resolver_parity.py` pins the two copies together: the
server decides whether a credential is fresh and the sidecar reports freshness
independently, so a divergence would have them disagree about whether a login is
alive.

| | Copy | Read by |
|---|---|---|
| server | `app/core/expiry.py::expiry_seconds` | `app/services/credentials/provider.py` (freshness probe) and `app/core/utils.py` (`IdentityExtractor.exp_from_tokens`, the single source of truth for a stored bundle's expiry — the token cache, the auto-refresher and Credentials all read through it) |
| sidecar | `scripts/sidecar_pkg/expiry.py::expiry_seconds` | `scripts/sidecar.py` (freshness probe) and `scripts/sidecar_pkg/xai_renewer.py` (a JWT's `exp` claim) |
