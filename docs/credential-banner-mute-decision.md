# Credential banner mute decision

Decision for #1938: **add a per-source mute toggle in Settings → Credentials
(`SourceRow`), persisted in browser `localStorage`** (option B).
Implementation is tracked in #1969.

## Context

`credentialsNeedingAttention()` in `webapp/src/lib/credentialAttention.ts`
returns every enabled, non-redundant, non-unused credential source whose
status is one of `expired`, `expiring`, `invalid` or `failing`. Each result
is identified by `provider`, `accountId` and `sourceId` (taken from
`CredentialSourceView`). `webapp/src/features/home/Banners.tsx` shows all of
them in one dismissible `credentials` banner whose dismissal fingerprint is
the sorted set of unhealthy sources, so one dismissal covers every credential
until the set changes.

The current levers are coarse:

- disabling a source (`source.enabled = false`) removes it from
  `credentialsNeedingAttention()` but stops collecting with it;
- removing a removable machine source in `SourceRow.tsx` deletes it;
- the banner dismissal is banner-wide, not per credential.

`SourceRow.tsx` is rendered by `SourceList.tsx` in both
`webapp/src/features/settings/sections/credentials/ByProviderView.tsx` and
`ByMachineView.tsx`.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A. Per-credential mute action on the Home banner | Fixes noise where it appears | The banner collapses multiple credentials into one count, so per-credential actions need expansion; cramped on mobile; no natural unmute location |
| B. Per-source mute toggle in Settings → Credentials `SourceRow` | Discoverable where sources are managed; works in ByProvider and ByMachine views; clear Muted badge and Unmute control | Not on Home; requires state, copy and tests; browser-local unless stored server-side |
| C. Snooze ("remind me in N days") | Handles temporarily accepted problems and resurfaces later | Most complexity (TTL, expiry UI, revisit logic); still needs a per-source row; can hide a credential that is breaking collection |
| D. Not planned — disable/remove is enough | No new state, UI or tests | Disabling stops collection; deletion is destructive; no way to silence only the banner for an unused credential that should stay configured |

## Decision

Option B: one per-source mute toggle in Settings → Credentials, with the
mute stored in browser `localStorage`.

### Storage and identity

- One `localStorage` key, `runway:credential-mutes`, holds the muted
  identities as JSON. All access goes through safe helpers like
  `webapp/src/lib/bannerDismissal.ts`, so private-mode or quota errors do not
  break the page.
- `credentialMuteKey(source)` (new `webapp/src/lib/credentialMute.ts`) is
  the identity producer: a JSON-encoded tuple of `provider_id`, `account_id`
  and `source_id` (not a delimiter join, because account ids can contain
  `::`). The consumers are `credentialsNeedingAttention()`, `SourceRow` and
  the reconcile helper below.
- Scope is per browser/device, matching banner dismissals: clearing site data
  clears mutes and another device keeps its own state. A server-side
  `CredentialSource` field is deliberately not added (see Out of scope); it
  would need a schema/ALTER-list change, API wiring and cross-device
  semantics.

### Lifecycle

- Created by clicking the mute control in `SourceRow`; persists across
  reloads and restarts.
- `credentialsNeedingAttention(inventory, mutedKeys = readCredentialMutes())`
  skips muted identities and stays pure for tests. Because the credentials
  banner fingerprint is built from the remaining unhealthy sources, muting
  one credential keeps attention for all others; muting the last one hides
  the banner.
- A mute ends on:
  - manual Unmute in `SourceRow`;
  - the source disappearing from the credential inventory (absent from
    `reconcileCredentialMutes(inventory)`);
  - the source reaching status `'valid'` (`reconcileCredentialMutes`),
    so a later relapse re-alerts. `'stale'` and `'unknown'` keep the mute
    because recovery is unconfirmed.
- Mute only affects attention aggregation in the webapp. It does not change
  collection, credential status, webhook alerts, Data Health, or Settings
  status badges.

### UI copy and locations

- `SourceRow.tsx` action cluster gains an icon button next to Refresh/Remove,
  shown for sources that `credentialsNeedingAttention` would include (or
  that are currently muted):
  - accessible label: `Mute alerts for ${rowName}` /
    `Unmute alerts for ${rowName}` (using the existing `rowName`);
  - tooltip when unmuted: "Hide this credential from the Home attention
    banner on this browser."
- A muted row shows a `Muted` badge beside the status badges, with the
  tooltip "Muted from the Home attention banner on this browser."
- The control appears in both ByProvider and ByMachine views because both go
  through `SourceRow`. The Home banner needs no per-row UI: it already links
  to `/settings/credentials`, where the operator can mute or unmute.

## Affected files and implementation outline

- New `webapp/src/lib/credentialMute.ts`: key producer, storage read/write,
  `reconcileCredentialMutes(inventory)`.
- `webapp/src/lib/credentialAttention.ts`: accept muted keys in
  `credentialsNeedingAttention` and filter before fingerprinting.
- `webapp/src/features/home/Banners.tsx` (or the shared attention hook):
  reconcile mutes when the inventory resolves so recovered/removed sources
  are pruned.
- `webapp/src/features/settings/sections/credentials/SourceRow.tsx`: mute /
  unmute button, Muted badge and tooltip.
- Tests: extend `webapp/src/lib/credentialAttention.test.ts`,
  `webapp/src/features/home/Banners.test.tsx` and
  `webapp/src/features/settings/sections/credentials/SourceRow.test.tsx`;
  add `credentialMute.test.ts` for key round-trip (including `::` in
  account ids), storage failures and reconcile rules.

## Follow-up work

- #1969: implement the per-source mute control and shared mute helpers
  (attached to epic #1047).

## Out of scope

- Implementing the toggle (tracked in #1969).
- Server-side/account-wide mute, `CredentialSource` schema or API changes,
  snooze/remind-later UI, changes to webhook alerts or credential status
  calculation, and the separate status-churn dismissal bug.
