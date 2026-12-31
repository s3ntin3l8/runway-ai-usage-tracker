# Attention banner surfacing decision

Decision for #1937: **keep the full attention banners on Home and add a
critical-only attention indicator to the Home navigation item** (option D,
the hybrid). Implementation is tracked in #1968.

## Context

`webapp/src/features/home/Banners.tsx` renders seven attention banners plus
`CredentialFileMigrationNotice`. The seven banners are rendered only by
`HomePage.tsx`, and their data hooks live there; the migration notice is
shared with the Settings → Credentials view
(`webapp/src/features/settings/sections/credentials/CredentialsSection.tsx`):

| Banner kind | Tone | Source hook | Primary action |
|---|---|---|---|
| `collection` | critical | `useFleet` (30 s) | `/settings` or `/fleet` for keep-alive failures |
| `unmapped` | critical | `useCredentialBanners` (300 s) | `/settings/credentials` mapping view |
| `source-blocked` | critical | `useCredentialBanners` (300 s) | `/settings/credentials?view=unavailable` |
| `credentials` | critical | `useCredentialBanners` (300 s) | `/settings/credentials` |
| `anomalies` | warning | `useAnomalies` (300 s) | none (informational) |
| `alert-channel` | warning | `useDataHealthReport(300_000)` | `/settings/webhooks` |
| `data-health` | warning | `useDataHealthReport(300_000)` | `/settings/data-health` |

`useCredentialBanners` reads `GET /api/v1/system/credentials`, which does a
request-time scan of the server host (see the comment in
`webapp/src/features/home/queries.ts`), so it polls every five minutes
rather than every minute. `useFleet` reads `GET /api/v1/usage/fleet`.

`webapp/src/components/layout/AppShell.tsx` mounts only `UpdateBanner`,
`OfflineBanner` and `InstallHintBanner`. `Sidebar.tsx` and `BottomNav.tsx`
render the shared items from `webapp/src/components/layout/nav.ts`; the only
existing nav indicator is the Fleet update badge from
`useFleetUpdateCount()` in `webapp/src/features/fleet/queries.ts`, which
reuses the cached `['fleet', 'sidecars']` query (60 s).

Dismissals are stored in `localStorage` per banner kind, under
`runway:banner-dismissed:<kind>`, against a fingerprint of the condition
(`Banners.tsx`, `webapp/src/lib/bannerDismissal.ts`). When a condition
recovers, `Banners.tsx` removes its stored dismissal so a later relapse
shows the banner again.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A. Keep Home-only | No new polling, UI or storage changes | Critical failures stay invisible on Provider, Fleet, Insights, History and Settings |
| B. Mount `Banners` globally in `AppShell` | Visible everywhere; existing dismissal logic would carry across routes | Polls all four hooks on every route, including the host-scanning credentials inventory and the 30 s fleet query; full-width banners push content down on every page; warning noise on unrelated tasks |
| C. Home nav badge only | Low visual intrusion; follows the Fleet update badge pattern | Needs shell-level attention data; a bare count does not explain which issues are active without navigating to Home |
| D. Hybrid: critical-only Home nav indicator + Home-only full banners | Critical signals visible from any route and on mobile; warnings stay out of the way; reuses existing query cache and dismissal model | Shell keeps `useFleet` and `useCredentialBanners` warm on non-Home routes; indicator and banner must share one classification helper |

## Decision

Option D.

### Global indicator

- Only the four critical kinds are eligible for the Home nav indicator:
  `collection`, `unmapped`, `source-blocked`, `credentials`.
- Show the indicator on the Home nav item (`to === '/' in NAV_ITEMS`, which
  also stays active on `/provider/*` via `nav.ts`):
  - desktop `Sidebar.tsx`: a warning count `Badge` with a `title` and
    `sr-only` text, matching the Fleet update badge;
  - mobile `BottomNav.tsx`: a warning dot plus `sr-only` text, matching the
    Fleet update dot;
  - accessible name states the number of active critical attention items
    (for example "2 attention items on Home").
- The indicator counts active critical kinds that are **not** dismissed with
  their current fingerprint. Dismissing a critical banner on Home hides that
  kind from the indicator as well; recovery removes the dismissal through the
  existing cleanup and therefore clears the indicator.
- No separate bell or top-bar banner; the Home nav item is the single global
  entry point.

### What stays Home-only

- Warning kinds: `anomalies`, `alert-channel`, `data-health`.
- The full banner rows themselves (tone, copy, links, dismiss buttons),
  rendered only by `HomePage.tsx`. `CredentialFileMigrationNotice` stays
  shared as today (Home and Settings → Credentials) and is not part of the
  attention indicator.
- Banner conditions, fingerprint inputs, dismissal storage keys and the
  existing recovery cleanup are unchanged.

## Affected files and implementation outline

- New `webapp/src/features/home/attention.ts`:
  - pure `selectAttentionState(...)` owning the seven-kind table,
    fingerprints, active/loaded flags and critical classification currently
    inline in `Banners.tsx`. Both `Banners.tsx` and the nav indicator
    consume it so they cannot drift;
  - `useAttentionBadge()`: the producer for the indicator, consuming the
    existing query hooks/keys (`queryKeys.usage.fleet`,
    `queryKeys.system.credentials`) and the dismissal helpers.
- `webapp/src/features/home/Banners.tsx`: replace its inline condition/fingerprint
  computation with `selectAttentionState`; keep rendering, dismissal and
  recovery cleanup unchanged.
- `webapp/src/components/layout/Sidebar.tsx` and `BottomNav.tsx`: render the
  Home indicator for the `/` nav item via `useAttentionBadge`. Leave the
  Fleet update badge unchanged.
- `webapp/src/features/home/HomePage.tsx`: keeps its existing query calls and
  `Banners` mount; `useAnomalies` and `useDataHealthReport` stay Home-only.
- Tests: extend `webapp/src/features/home/Banners.test.tsx`,
  `Sidebar.test.tsx` and `BottomNav.test.tsx`; add pure tests for
  critical/warning classification and dismissal suppression.

## Polling and query impact

- On Home, the hooks and cadences are unchanged: fleet 30 s, credentials
  300 s (host scan), anomalies 300 s, data health 300 s.
- The shell indicator only needs the two critical data sources,
  `useFleet` (30 s) and `useCredentialBanners` (300 s), using the same
  TanStack Query keys as Home so navigating between Home and other routes
  does not duplicate requests.
- Additional cost on non-Home routes: `/api/v1/usage/fleet` every 30 s and
  the host-scanning `/api/v1/system/credentials` every 300 s while the app
  is open. This is accepted for the single-user self-hosted deployment; if it
  is later judged too expensive, the hook can be pointed at a small
  admin-gated aggregate attention endpoint without changing the banner or
  indicator contract.
- `useCredentialBanners` keeps `retry: false` (admin-gated, may 403 on a
  locked-down remote instance); on such an instance the credential-derived
  indicator is simply absent, same as the Home banner today.

## Follow-up work

- #1968: implement the shared attention selector/hook and the Home nav
  indicator (attached to epic #1047).

## Out of scope

- Implementing the indicator (tracked in #1968).
- Global AppShell banners, a top-bar indicator, new backend endpoints, or
  changes to banner conditions, copy, dismissal storage or the Fleet update
  badge.
