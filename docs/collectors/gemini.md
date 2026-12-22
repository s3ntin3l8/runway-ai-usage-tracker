# Gemini

**File:** `app/services/collectors/gemini.py`

Google Gemini CLI quota from Google Cloud Code, plus per-message usage events the sidecar extracts from Gemini CLI session logs.

## At a glance

- **Strategies** (`STRATEGIES` in `gemini.py`): `api` only, run on the server. No enrichment strategy is declared; token breakdowns arrive as sidecar usage events (see [Card provenance labels](../collection_logic.md#card-provenance-labels)).
- **Cards:** one per model class the quota response reports (`Gemini Flash`, `Gemini Pro`, `Gemini Flash Lite`, or the raw model id), deduplicated per class, preferring the bucket that carries concrete numbers. Percent-only buckets use `unit_type: percent`; buckets with a limit use the token type.
- **Labels:** `data_source=api`; `input_source` is `sidecar` or `config` by where the OAuth bundle came from.

## Credentials

| Source | Where it comes from | Runs in | Notes |
|---|---|---|---|
| `~/.gemini/oauth_creds.json` | Gemini CLI login | sidecar | Also `<Gemini config dir>/oauth_creds.json`. Maps `access_token`, `refresh_token`, `id_token`, `expiry_date`, `client_id`. The only way a CLI login reaches the server. |
| Settings, OAuth Token | Pasted manually | server | An access token. |
| `GEMINI_OAUTH_CLIENT_ID`, `GEMINI_OAUTH_CLIENT_SECRET` | Environment | server | Optional overrides for refresh. Client id resolves from the env var, then the bundle, then the `id_token` audience, then the well-known Gemini CLI client. |

Google does not rotate Gemini's refresh token, so the server refreshes an expired access token itself (`oauth2.googleapis.com/token`) and writes it to its own token cache, never to the CLI's file.

## Endpoints

| Endpoint | Notes |
|---|---|
| `POST cloudcode-pa.googleapis.com/v1internal:loadCodeAssist` | Project discovery (`cloudaicompanionProject`) and tier. |
| `POST cloudcode-pa.googleapis.com/v1internal:retrieveUserQuota` | Per-model quota buckets (`remainingFraction`, optional `quotaLimit`/`quotaRemaining`, `resetTime`). |

## Usage events (sidecar)

Source: `~/.gemini/tmp/<project>/chats/session-*.jsonl` (plus `~/.gemini/sessions` and `~/.config/gemini/sessions`), parsed by `scripts/sidecar_pkg/event_extractors/gemini.py`.

- **Records:** `type: "gemini"` records with a non-empty `tokens` dict (`input`, `output`, `cached`, `thoughts`). `input` includes `cached`, so fresh input is `input - cached`; `cached` is cache read and `thoughts` is reasoning. Gemini CLI does not emit cache-write tokens.
- **Event id:** the record's own `id`, else `<session>|line_<n>`. The file stem is the session id; the project root comes from the sibling `.project_root` file.
- **Model:** `normalize_gemini_model` maps raw names to versioned cost buckets (tier and major version), unlike the coarser pro/flash/flash-lite quota cards.
- **Cache writes (effective 2027-01-12):** Google's pricing and caching docs (`https://aistudio.google.com/docs/pricing`, `/docs/caching#gemini-4-caching-pricing-changes`, checked 2026-12-21) announce: *"Starting January 12, 2027, cache writes on all Gemini 4 models cost 1.25x your service tier's base input rate. In exchange, prompt caching becomes more predictable with a default minimum 5-minute TTL for the 95% read discount (0.05x). You can opt out of cache writes ahead of time."* `gemini-4-helium` is covered alongside Hydrogen, Neon, and Carbon (`1.25x`: Helium/Hydrogen `$1.875`, Neon `$3.75`, Carbon `$5.00` per 1M); the `0.05x` read discount is unchanged (`$0.075` on `$1.50`). Gemini 3 and earlier are unaffected, Batch API is temporarily exempt, and `gemini-4-argon` is absent from Google's pricing page (left without a `2027-01-12` row). Producer coverage in Runway:
  - `scripts/sidecar_pkg/event_extractors/gemini.py` and `antigravity.py`: **do not** report cache writes (both hardcode `tokens_cache_create = 0`).
  - `scripts/sidecar_pkg/event_extractors/hermes.py`: **does** pass `smu.cache_write_tokens` as `tokens_cache_create` (including when `provider_id="gemini"`).
  - `scripts/sidecar_pkg/event_extractors/opencode.py` and `otel_receiver.py` emit `tokens_cache_create` for other providers, not `provider_id="gemini"`.
  - `app/services/collectors/gemini_api.py`: quota-only (emits no usage events).
  - Dated rows with `effective_from = "2027-01-12"` are seeded in `app/services/pricing_seed_rows/gemini.py` and `antigravity.py` for `gemini` and `antigravity` across Helium, Hydrogen, Neon, and Carbon; existing rows remain untouched.
- **Service tiers (not detectable):** Google publishes Priority (`1.8x`), Batch (`0.5x`), and Flex (`0.5x`) multipliers relative to Standard for `gemini-4-helium`, `gemini-4-hydrogen`, `gemini-4-carbon`, and `gemini-4-neon` (input, output, and cached input; `https://aistudio.google.com/docs/pricing`, checked 2026-12-21). These tiers cannot be detected or priced from local logs, so all Gemini events bill at Standard rates:
  - **Gemini CLI** (65 JSONL files, 6,044 `type: "gemini"` records in `~/.gemini/tmp`): record keys are strictly `id`, `timestamp`, `type`, `content`, `thoughts`, `tokens`, `model`, `toolCalls`; `tokens` keys are strictly `input`, `output`, `cached`, `thoughts`, `tool`, `total`. No tier, speed, or traffic-type field is emitted.
  - **Hermes** (4 `state.db` files — default, `coder`, `investigator`, `review-bot` — checked 2026-12-21, matching `tests/fixtures/hermes_fixture.py`): `sessions`, `session_model_usage`, and `messages` have no tier, speed, or traffic-type column (only `billing_provider`, `billing_base_url`, and `billing_mode`).
  - For Antigravity CLI (separate `provider_id="antigravity"` pipeline), see [antigravity.md](antigravity.md#pricing-notes).

## Troubleshooting

| Symptom | Fix |
|---|---|
| Missing gemini-3 models | `loadCodeAssist` must return a valid `cloudaicompanionProject`; the project parameter is required for them. |
| Token refresh fails | Set `GEMINI_OAUTH_CLIENT_ID` and `GEMINI_OAUTH_CLIENT_SECRET` (the values are in the Gemini CLI's `oauth2.js`). |
| Always 0% used | Expected on a generous tier. |
| `make dev` shows no Gemini login | The server reads no credential files; use `make dev-all`. |

## Related files

| File | Purpose |
|---|---|
| `app/services/collectors/gemini.py` | Collector entry point and strategy table |
| `app/services/collectors/gemini_api.py` | Cloud Code quota strategy and card shaping |
| `app/services/collectors/gemini_oauth.py` | OAuth bundle handling and refresh |
| `app/services/collectors/oauth_base.py` | Shared OAuth token handling |
| `app/services/collectors/base.py` | Collector base class |
| `app/services/model_normalization.py` | Gemini model bucketing |
| `scripts/sidecar.py` | Credential rules, session discovery, event dispatch |
| `scripts/sidecar_pkg/event_extractors/gemini.py` | Gemini CLI usage events |
