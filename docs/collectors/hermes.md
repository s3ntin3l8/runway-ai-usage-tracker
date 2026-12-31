# Hermes

**File:** `scripts/sidecar_pkg/event_extractors/hermes.py`

Sidecar-only extractor that turns the token usage and cost recorded in local Hermes Agent
SQLite databases (default and named profiles) into usage events. There is no server collector
and no quota card.

## At a glance

- **Sidecar only.** `hermes` is not in `app/core/registry.json`. It exists only as a sidecar
  overlay provider (`add_providers.hermes` in `scripts/sidecar_registry_overlay.json`), so the
  server never lists it. The server receives events and files them under the canonical
  provider they map to. See [minimax_code.md](minimax_code.md) for the same arrangement.
- **Events:** one event per positive delta of a `session_model_usage` slice
  (`kind="message"`). `entrypoint` is `hermes` for `api_server` sessions and
  `hermes-<source>` otherwise (`hermes-discord`, `hermes-cron`, `hermes-webui`).
- **No cards**, so `data_source`/`input_source` do not apply. Attribution is described under
  [Account attribution](#account-attribution).

## Credentials

None. The extractor reads local files; detection rules (`~/.hermes/state.db`,
`~/.hermes/config.yaml`) only tell the sidecar Hermes is installed.

| Source | Where | Runs in | Notes |
|---|---|---|---|
| `$HERMES_HOME/state.db` and `$HERMES_HOME/profiles/*/state.db` | env override | sidecar | Optional |
| `~/.hermes/state.db` | default profile | sidecar | |
| `~/.hermes/profiles/*/state.db` | named profiles | sidecar | |

Paths are resolved and deduplicated. Databases are opened read-only
(`file:<path>?mode=ro`) so active Hermes writers are never blocked.

| Variable | Default | Purpose |
|---|---|---|
| `HERMES_HOME` | `~/.hermes` | Extra Hermes root to scan |
| `HERMES_ACCOUNT_LABEL` | `default` | Host-level account for events that stay on Hermes (not for events mapped to an upstream provider) |
| `RUNWAY_CONFIG_DIR` | `~/.config/runway` | Base for sidecar state, including the watermark log |
| `SIDECAR_BOOTSTRAP_DAYS` | `90` | History window imported on first run |

## Usage events (sidecar)

Source tables in `state.db`: `sessions` (id, source, profile, start time, cwd, git branch) and
`session_model_usage`, keyed by `(session_id, model, billing_provider, billing_base_url,
billing_mode, task)` with call, token (input, output, cache read and write, reasoning) and
cost (`estimated_cost_usd`, `actual_cost_usd`) counters.

The counters accumulate over a session slice's life, so the extractor keeps a high-water mark
per slice and emits only positive deltas. Event id:

```
hermes|<profile>|<session_id>|<model>|<task>|c<api_call_count>s<emission_seq>
```

(`<task>` is `main` when the row has none.) Each billing route counts its calls on its own, so when
a profile's session, model and task has more than one route (in `session_model_usage` or already in
the watermark), the id gets a suffix:
`|r<12 hex>`, a truncated SHA-256 of the billing provider, base URL and mode. It is hashed because a
base URL can carry secrets. With a single route there is no suffix, and an id that is already
pending is resent unchanged when a second route appears.

### Session names

`parse_hermes_session_names` reads `sessions.title` (never a message) for sessions that have usage rows and
emits one `generated` record per (provider id, session), using the same provider resolution as the events,
so a session retagged to `opencode` or `xai` is named there. A blank title yields no record; the dashboard
then shows the end of the session id, because every Hermes id shares its start. The scan is skipped while
the database and its WAL are unchanged. See [Session names](../collection_logic.md#session-names).

The OpenCode console names a request by the `x-opencode-session` header Hermes sent, which is not the
physical session id, so each title is also emitted under that id (`sessions.session_key`, `parent_session_id`
and `conversation_generations` are read; still no message text):

- A session with a non-empty `session_key` (a gateway conversation) is named under
  `gwk_` + the first 24 hex characters of `sha256("<source>|<session_key>|<generation>")`, where
  `<generation>` is the `conversation_generations` row for `(source, session_key)`, or empty when there is none.
  Checked against a real gateway `state.db` (an `api_server` session with no generation row).
- A session without a key is also named under its compression-lineage root: the end of the
  `parent_session_id` chain, where each hop is a non-fork child (not `source = 'tool'`, no
  `_branched_from` / `_delegate_from` / `_reset_from` naming the parent in `model_config`) of a parent whose `end_reason` is
  `compression` (Hermes's `get_compression_lineage`). The lineage rule is not yet checked against a real
  compressed session.
- A fork, delegate or tool child keeps its own id upstream, so it is named under its physical id only and never
  overwrites its parent's `gwk_` or root id. A generation of 0 counts as no generation.
- When several sessions of one conversation or lineage share an id, the most recently started one supplies
  the title. Limitation: sessions sharing a `session_key` across `/new` resets all hash with the current
  generation, so an older generation's title can show until the current session has one.

### Watermark log

State lives in `hermes_watermark.jsonl` under the sidecar state dir
(`~/.config/runway/sidecar/`, or `%APPDATA%\runway\sidecar\` on Windows). Code is in
`scripts/sidecar_pkg/hermes_watermark.py`.

- Append-only: each line holds a database path and the slices that changed. Marks are keyed by
  database, account, profile, session, model, billing provider and task, and each carries a
  `last_seen` time.
- Writes are flushed and synced before the cycle returns. The emission counter is part of the
  event id, so a lost mark would reuse an id the server already holds and drop usage.
- A delta is first written as *pending* (provider id, event id, timestamp and the counters it reaches), before
  the push. It is committed once the server accepted its batch or the batch is in the offline
  queue (`scripts/sidecar_pkg/hermes_attempts.py`). Until then every cycle sends it again with the
  same provider id, event id and tokens, so the server drops it if the first attempt did arrive; usage added
  since goes in a second event that does not overlap it. A new delta that cannot be written down is
  not sent.
- A torn line is skipped. The log is compacted once it holds more lines than the state.
- A flat legacy `hermes_watermark.json` is read once and recorded by a
  `hermes_watermark.json.migrated` marker; the legacy file is left on disk.

### Pruning

A mark is forgotten only when its slice has been idle for more than 30 days and its source is
provably gone (the database file is missing, or the row is gone from a database that still
exists). Both conditions matter: a re-emitted event with a restarted counter has a different id,
so the server would count the session's whole lifetime again. Pruning also runs on a host with
no Hermes database left.

## Account attribution

Hermes stores no upstream account identity: `sessions.user_id` is a chat-platform id and
`session_model_usage` only names `billing_provider`. Events that map to a canonical provider
therefore carry `account_id="default"`, `account_source="default"`, and the server holds them
in `pending_usage_events` rather than polluting a labeled account.

1. **Native identity.** `EventIngestor._native_identity_account()` stamps the event with the
   account the host's own collector reported for that provider (`account_source="local"`)
   when exactly one current, enabled, non-rejected credential on this host answers. Operator
   tags always win and archived accounts take no new usage. Only providers whose credential
   carries an identity can resolve this way (Anthropic, xAI); `related_account_provider_ids()`
   mappings are not consulted. A provider whose client can pool several keys (OpenCode Go)
   does not resolve this way once it has more enabled, non-archived accounts than this host
   reported: Hermes may be using the one the sidecar cannot see, so the events are held for
   assignment (`POOLED_KEY_PROVIDERS` in `app/services/event_ingestor.py`).
2. **Operator assignment.** Unresolved events appear in Fleet as "Unassigned usage"; assigning
   an account creates a `credential_tags` record scoped to this sidecar. Later cycles receive
   it via `/fleet/config` (`server_account_tag_hints`) and events carry `account_source="tag"`.
   The account list also offers archived accounts and related-provider accounts (for example
   Gemini usage to an Antigravity account, via `_RELATED_ACCOUNT_PROVIDERS` in
   `app/services/account_identity.py`). Hints can be stale for about 10 minutes.
3. **Unmapped providers** (`hermes-<billing_provider>`) keep the host's Hermes label.

## Canonical provider mapping

`scripts/sidecar_pkg/hermes_providers.py` maps `billing_provider` (plus model and base-URL
heuristics when it is missing or generic, such as kimi models and `:free` models) to a
`provider_id`. As the last fallback the exact id `DeepSeek-Flash` (MiniMax's DeepSeek resale)
maps to `minimax`.

When a usage row has neither a billing provider nor a base URL, the sidecar looks for
routed rows in the same session with the same model name, ignoring case. If all rows
with a non-generic provider resolve to one canonical provider, the sidecar uses a
sibling's route for the event, its OpenCode tier and the session title. Otherwise
the existing provider fallback applies.

For a row with a task and no route or qualifying sibling, the sidecar waits up to
120 seconds from the row's `first_seen`. The watermark log records the hold without
advancing the counters. Later cycles reread the row even after a restart or if the
event cutoff has passed it. The sidecar emits the row once a sibling supplies the
route or the wait expires. Event ids and watermark keys still use the original row's
values.

| Hermes `billing_provider` | `provider_id` |
|---|---|
| `kimi-coding`, `kimi` | `kimi_coding` |
| `minimax`, `minimax-oauth`, `minimax-coding-plan` | `minimax` |
| `opencode-go`, `opencode-zen`, `opencode` | `opencode` |
| `opencode-free` | `opencode-free` |
| `openrouter` | `openrouter` |
| `deepseek`, `deepseek-api` | `deepseek` |
| `anthropic`, `gemini`, `ollama`, `ollama-cloud` | same name |
| `xai`, `xai-oauth`, `xai-api` | `xai` |
| anything else | `hermes-<billing_provider>` |

## Troubleshooting

| Symptom | Fix |
|---|---|
| No events | Check that `state.db` exists under the discovery paths above and has sessions, and that the sidecar log shows Hermes collection. The watermark may already cover the sessions; delete `hermes_watermark.jsonl` to re-scan (the `.migrated` marker prevents the legacy baseline from being restored). |
| Events in "Unassigned usage" | Expected for providers with no native identity (MiniMax, Kimi, Ollama, OpenRouter, DeepSeek). Assign once in Fleet; later events follow the tag. |
| Old events under `hermes-*` ids | `scripts/reclassify_hermes_pending.py` retags pending and legacy rows to canonical providers (dry-run first). A `hermes` row with an unrecognised model stays put unless `--assume-opencode` is passed. |
| Gemini events unpriced after redirect to Antigravity | Hermes sends raw Gemini model ids that do not match Antigravity price rows; cost falls back to Hermes' reported value. |

## Related files

| File | Purpose |
|---|---|
| `scripts/sidecar_pkg/event_extractors/hermes.py` | Event parser |
| `scripts/sidecar_pkg/hermes_providers.py` | Billing-provider resolution |
| `scripts/sidecar_pkg/hermes_watermark.py` | Discovery, watermark log, compaction, pruning |
| `scripts/sidecar_pkg/canonical_providers.py` | Shared canonical provider map |
| `scripts/sidecar_registry_overlay.json` | Sidecar-only provider entry |
| `scripts/reclassify_hermes_pending.py` | Reclassify legacy Hermes pending events |
| `app/services/event_ingestor.py` | Holding back and native-identity resolution |
| `app/services/credentials/sources.py` | `sidecar_native_accounts()` |

## Console events for pooled OpenCode Go keys

Hermes records no credential per call, so with several `opencode-go` keys its events cannot be tied to one. An account with a workspace-level API key (or console cookies) is read from the OpenCode console's request log instead, which is exact; once every enabled OpenCode account does, the sidecar's Hermes `opencode` events are superseded and the Unassigned queue empties. See [OpenCode, Usage events (console)](opencode.md#usage-events-console).
