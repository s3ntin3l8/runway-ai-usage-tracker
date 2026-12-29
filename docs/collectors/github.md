# GitHub Copilot

**File:** `app/services/collectors/github.py`

GitHub Copilot quota. One endpoint returns the plan and either quota snapshots (paid plans) or limited/monthly quotas (free plan).

## At a glance

- **Strategies:** `api` only (`copilot_internal/user`); there is no fallback endpoint. Results are cached for 5 minutes.
- **Cards:** one per quota the plan reports, variant `Copilot` service: `Completions` and `Chat` (free plan, from `limited_user_quotas` against `monthly_quotas`), or `Premium Interactions`, `Chat`, `Completions`, `Included Credits` from `quota_snapshots` (metrics with `has_quota: false` are skipped). Snapshot cards are `window_type: monthly`, `unit_type: requests`. A free-plan quota without a known total shows no percentage rather than inventing one.
- **Labels:** `data_source=api`; `input_source` is `config`, `server` or `sidecar` by where the token came from. See [Card provenance labels](../collection_logic.md#card-provenance-labels).
- **Account identity:** an account is keyed by its GitHub login (`/user` returns `login` for every token type and it never changes), never by email, which is only the display label. The server host's `git config user.email` and `gh` login are not consulted: they identify the host, not the token.

## Credentials

The collector uses the first one the server finds: Settings key, then env, then Runway's own `github_oauth.json`. Every machine-reported credential is kept as its own row in Settings, Credentials.

| Source | Detected by | Notes |
|---|---|---|
| Settings key | server | A token pasted in the provider dialog. |
| `GITHUB_TOKEN` / `GH_TOKEN` | server and sidecar | Environment variable; both set to one value count once. |
| Sign in with GitHub (device flow) | server | Button in the GitHub account dialog. The token is stored encrypted at `<config dir>/github_oauth.json` (`GITHUB_OAUTH_PATH`), counts as evidence for the account while the file exists, and Disconnect deletes it. Sidecars never ship this file. |
| `gh` CLI `hosts.yml` | sidecar | `~/.config/gh/hosts.yml` (Linux/macOS) or `%APPDATA%\GitHub CLI\hosts.yml`. |
| `gh` CLI keyring | sidecar | `gh auth token`, for `gh` 2.40 and later, which keeps the token in the OS keyring. Skipped when it returns a token already found. On macOS the sidecar does not run `gh`: it reads the `gh:github.com` Keychain item itself once the **GitHub CLI** Keychain source is authorized. gh keeps one item per logged-in account plus an account-less copy of the active token, and the sidecar reads that active-token item, the one `gh auth token` returns. |
| Editor Copilot sign-in files | sidecar | `apps.json` / `hosts.json` under `~/.config/github-copilot` (or the platform data dir), written by JetBrains, Neovim, Xcode and Zed. `github.com` entries only; the known client ids are tried first. See [Several accounts in one file](#several-accounts-in-one-file). |
| Copilot CLI plaintext token | sidecar | `~/.copilot/config.json` (`authTokens` / `copilotTokens` for `https://github.com:<login>`). Holds a token only on a machine without an OS keychain; each logged-in account is its own credential. `$COPILOT_HOME/config.json` is read too, when the sidecar's own environment sets `COPILOT_HOME` (a service-run sidecar does not inherit your shell). |
| Windows Credential Manager | sidecar | Target `git:https://github.com` (Git Credential Manager). |
| Copilot CLI, Windows Credential Manager | sidecar | One entry per account, `https://github.com:<login>.copilot-cli`, holding the bare token. Only the token is sent; each entry has its own origin, `keychain:copilot-cli#<12 hex>` (a hash of the target, so a renewed token keeps it). A token already found by another source is skipped. There is no entry when the CLI signs in through `gh`; the `gh` rows cover that machine. macOS and a Linux desktop keyring are not read. |

### Several accounts in one file

The editor files and the Copilot CLI's `config.json` can hold tokens for several accounts. The sidecar sends one credential per distinct token, and the server identifies each through `/user`.

- A file with one token has the origin `path:<file>`, so existing tags stay valid.
- A file with several has one origin per entry, `path:<file>#<12 hex>`. The suffix hashes the entry's key, not the token, so refreshing a token keeps the origin. The key and the login in it are never sent or logged.
- A tag on the plain origin does not apply to the suffixed ones, and a new entry never inherits a sibling's tag. Tag each entry if the server cannot identify it.
- Going from one account to several (or back) changes the origin form, so a tag written for the other form stops applying. Sources split off a plain origin keep its on/off switch and priority.
- An origin names a slot, not an account: signing another account into the same entry, or being left with one account in the file, can put a different account behind a tagged origin. The server keeps the `/user` login each tag was first used with. When another login appears, it re-tags that machine to the new login and publishes nothing under the old account.
- The same token under two entries, or in several files, is one credential.

Upgrade the server before the sidecars: an older server applies a tag on the plain origin to the suffixed ones.

Not detected: the VS Code Copilot extension (encrypted secret storage), the Copilot CLI's entry in the macOS Keychain or a Linux desktop keyring (the Windows one is read), GitHub Enterprise Cloud (`*.ghe.com`) sign-ins, browser cookies.

An OAuth token (from `gh auth login` or the device login) works best; a classic PAT may be rejected by the Copilot endpoints. The sidecar only forwards credentials and never calls the GitHub API; the server verifies the account with `/user`.

**Own OAuth app.** The device login uses the bundled public client id (`GITHUB_CLIENT_ID`, default `Iv1.b507a08c87ecfe98`). To use your own, create an OAuth App at GitHub Developer Settings, tick **Enable Device Flow** (without it the login returns 404), set `GITHUB_CLIENT_ID` in `.env`, and restart.

## Endpoints

| Endpoint | Notes |
|---|---|
| `GET api.github.com/copilot_internal/user` | Plan, `quota_snapshots`, and the free-plan `limited_user_quotas` / `monthly_quotas`. Sent with VS Code Copilot extension headers and `Authorization: token <token>`. |
| `GET api.github.com/user` | Login and identity. |
| `GET api.github.com/user/emails` | Display label. |

`copilot_internal/v2/token` is deliberately not called: it only mints a short-lived model-proxy token and carries no totals.

## Troubleshooting

| Symptom | Fix |
|---|---|
| No Copilot data | Check the token is set and belongs to an account with an active Copilot subscription (a classic PAT may be rejected). |
| 401/403 | Regenerate the token, or prefer `gh auth login` or Sign in with GitHub over a classic PAT; verify the subscription at github.com/settings/copilot. |
| Device login returns 404 | The OAuth App lacks Enable Device Flow. |
| Credential missing on a machine | The sidecar log (`~/.config/runway/sidecar/sidecar.log`) says `file read but no credential keys found` once per file when a rule's file exists but holds no token (a logged-out `gh`, or a token moved to the keyring). |
| `make dev` shows no `gh` login | The server reads no credential files; use `make dev-all`. |

`RUNWAY_CONFIG_DIR` overrides the config directory (where `github_oauth.json` lives), useful for Docker or multi-host setups.

## Related files

| File | Purpose |
|---|---|
| `app/services/collectors/github.py` | Collector: the Copilot internal API |
| `app/services/collectors/base.py` | Collector base class |
| `scripts/sidecar.py` | Credential rules (env, `hosts.yml`, keyring, editor files, Copilot CLI) |
| `app/core/registry.json` | `github` provider rules shared with the sidecar |
