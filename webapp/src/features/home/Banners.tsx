// Inline attention banners: collection failures, expiring/expired
// credentials, and usage anomalies. A dismissal is remembered in browser storage
// against a fingerprint of the banner's condition: it stays hidden across reloads,
// restarts and updates, and comes back only when the condition changes.

import { CredentialFileMigrationNotice } from '@/components/CredentialFileMigrationNotice';
import { useEffect } from 'react';
import { Link } from 'react-router';
import {
  TriangleAlert,
  BellOff,
  HeartPulse,
  KeyRound,
  Lock,
  TrendingUp,
  Unlink,
  X,
} from 'lucide-react';
import type {
  BlockedSource,
  FleetEntry,
} from '@/api/types';
import { removeDismissal, useBannerDismissal } from '@/lib/bannerDismissal';
import { sidecarLabel } from '@/features/fleet/queries';
import { timeAgo } from '@/lib/format';
import { cardStale, failingReason, reasonMentionsKeepAlive } from '@/lib/quota';
import { cn } from '@/lib/cn';
import { useCredentialMutes } from '@/lib/credentialMute';
import {
  ATTENTION_TONES,
  classifyAttention,
  dismissalKey,
  type AttentionInput,
  type AttentionKind,
} from './attention';

type BannersProps = AttentionInput;

export function Banners({ credentials, anomalies, fleet, dataHealth }: BannersProps) {
  const mutedKeys = useCredentialMutes();
  // One classification drives both rendering and clearing so the two cannot drift apart.
  const { kinds, failing, unhealthy, blocked, blockedSources, spikes, dataHealthErrors } =
    classifyAttention({ credentials, anomalies, fleet, dataHealth, mutedKeys });
  const machineNames = new Map((credentials?.machines ?? []).map((m) => [m.machine_id, m.name]));
  // A recovered problem forgets its dismissal, so a relapse with the same fingerprint
  // re-shows the banner instead of staying hidden forever.
  const resolvedKey = Object.entries(kinds)
    .filter(([, k]) => k.loaded && !k.active)
    .map(([kind]) => kind)
    .join(',');
  useEffect(() => {
    for (const kind of resolvedKey ? (resolvedKey.split(',') as AttentionKind[]) : []) {
      removeDismissal(dismissalKey(kind));
    }
  }, [resolvedKey]);

  // A failing card whose reason is about keep-alive is fixed in Fleet, not in generic settings.
  const staleCardOf = (e: FleetEntry) =>
    [e.critical_gauge, ...(e.secondary_limits ?? [])].find(
      (card) => card != null && cardStale(card),
    );
  const failingKeepAlive = failing.some((e) => {
    const card = staleCardOf(e);
    return card ? reasonMentionsKeepAlive(failingReason(card)) : false;
  });

  const failingLabel = (e: FleetEntry): string => {
    const staleCard = staleCardOf(e);
    const name = staleCard?.service_name || e.provider_id;
    const when = staleCard?.fetched_at || staleCard?.updated_at;
    const reason = staleCard ? failingReason(staleCard) : null;
    const label = when ? `${name} (last ok ${timeAgo(when)})` : name;
    return reason ? `${label}: ${reason}` : label;
  };

  const blockedSourceLabel = (s: BlockedSource): string => {
    const machine = sidecarLabel(machineNames, s.sidecar_id);
    const store = s.source_store ?? s.credential_origin;
    const detail = s.detail ? ` (${s.detail})` : '';
    const remedy = s.remedy ? ` ${s.remedy}.` : '';
    return `Cookie store unavailable on ${machine} — quota for ${s.provider_id} won't collect until ${store} is readable${detail}.${remedy}`;
  };

  return (
    <>
      <CredentialFileMigrationNotice inventory={credentials} />
      {kinds.collection.active ? (
        <Banner
          icon={<TriangleAlert className="size-4 shrink-0" aria-hidden />}
          kind="collection"
          fingerprint={kinds.collection.fingerprint}
        >
          <span>
            {failing.length === 1
              ? `Collection failing for ${failingLabel(failing[0])}.`
              : `Collection failing for ${failing.length} providers: ${failing
                  .slice(0, 3)
                  .map(failingLabel)
                  .join(', ')}${failing.length > 3 ? ` and ${failing.length - 3} more` : ''}.`}{' '}
            {failingKeepAlive ? (
              <Link to="/fleet" className="font-medium underline underline-offset-2">
                Open Fleet
              </Link>
            ) : (
              <Link to="/settings" className="font-medium underline underline-offset-2">
                Check settings
              </Link>
            )}
          </span>
        </Banner>
      ) : null}
      {kinds.unmapped.active ? (
        <Banner
          icon={<Unlink className="size-4 shrink-0" aria-hidden />}
          kind="unmapped"
          fingerprint={kinds.unmapped.fingerprint}
        >
          <span>
            {blocked.length === 1
              ? `Credential unmapped on ${
                  sidecarLabel(machineNames, blocked[0].sidecar_id)
                } — quota for ${blocked[0].provider_id} won't collect until it is assigned an account.`
              : `${blocked.length} credentials are unmapped — quota for ${[
                  ...new Set(blocked.map((b) => b.provider_id)),
                ].join(', ')} won't collect until they are assigned an account.`}{' '}
            <Link
              to={
                blocked.length === 1
                  ? `/settings/credentials?${new URLSearchParams({
                      view: 'mapping',
                      sidecar: blocked[0].sidecar_id,
                      provider: blocked[0].provider_id,
                      // Without a credential fingerprint ("#…"): it adds nothing to find the
                      // row and doesn't belong in history or logs.
                      origin: blocked[0].credential_origin.split('#')[0],
                    }).toString()}`
                  : '/settings/credentials?view=mapping'
              }
              className="font-medium underline underline-offset-2"
            >
              Assign account
            </Link>
          </span>
        </Banner>
      ) : null}
      {kinds['source-blocked'].active ? (
        <Banner
          icon={<Lock className="size-4 shrink-0" aria-hidden />}
          kind="source-blocked"
          fingerprint={kinds['source-blocked'].fingerprint}
        >
          <span>
            {blockedSources.length === 1
              ? blockedSourceLabel(blockedSources[0])
              : `${blockedSources.length} cookie stores are unreadable — quota for ${[
                  ...new Set(blockedSources.map((s) => s.provider_id)),
                ].join(', ')} won't collect until they are readable.`}{' '}
            <Link
              to="/settings/credentials?view=unavailable"
              className="font-medium underline underline-offset-2"
            >
              Review sources
            </Link>
          </span>
        </Banner>
      ) : null}
      {kinds.credentials.active ? (
        <Banner
          icon={<KeyRound className="size-4 shrink-0" aria-hidden />}
          kind="credentials"
          fingerprint={kinds.credentials.fingerprint}
        >
          <span>
            {unhealthy.length === 1
              ? `Credential for ${unhealthy[0].provider} (${unhealthy[0].accountName}) ${
                  unhealthy[0].status === 'invalid'
                    ? 'was rejected by the provider'
                    : unhealthy[0].status === 'failing'
                      ? 'keeps failing to collect'
                      : `is ${unhealthy[0].status}`
                }.`
              : `${unhealthy.length} credentials need attention (expiring, expired, rejected or failing).`}{' '}
            <Link to="/settings/credentials" className="font-medium underline underline-offset-2">
              Review credentials
            </Link>
          </span>
        </Banner>
      ) : null}
      {kinds.anomalies.active ? (
        <Banner
          icon={<TrendingUp className="size-4 shrink-0" aria-hidden />}
          kind="anomalies"
          fingerprint={kinds.anomalies.fingerprint}
        >
          <span>
            Unusual usage today:{' '}
            {spikes
              .slice(0, 2)
              .map((a) => `${a.provider_id}/${a.model_id} (${a.z_score_tokens.toFixed(1)}σ)`)
              .join(', ')}
            {spikes.length > 2 ? ` and ${spikes.length - 2} more` : ''}
          </span>
        </Banner>
      ) : null}
      {kinds['alert-channel'].active ? (
        <Banner
          icon={<BellOff className="size-4 shrink-0" aria-hidden />}
          kind="alert-channel"
          fingerprint={kinds['alert-channel'].fingerprint}
        >
          <span>
            Credential alerts have no delivery channel — an expired or rejected credential won't
            notify anyone.{' '}
            <Link to="/settings/webhooks" className="font-medium underline underline-offset-2">
              Add a webhook
            </Link>
          </span>
        </Banner>
      ) : null}
      {kinds['data-health'].active ? (
        <Banner
          icon={<HeartPulse className="size-4 shrink-0" aria-hidden />}
          kind="data-health"
          fingerprint={kinds['data-health'].fingerprint}
        >
          <span>
            {dataHealthErrors.length === 1
              ? `Data health found an issue: ${dataHealthErrors[0].title}.`
              : `Data health found issues in ${dataHealthErrors.length} checks.`}{' '}
            <Link
              to="/settings/data-health"
              className="font-medium underline underline-offset-2"
            >
              Review and fix
            </Link>
          </span>
        </Banner>
      ) : null}
    </>
  );
}

function Banner({
  icon,
  kind,
  fingerprint,
  children,
}: {
  icon: React.ReactNode;
  kind: AttentionKind;
  fingerprint: string;
  children: React.ReactNode;
}) {
  const { isDismissed, dismiss } = useBannerDismissal();
  const key = dismissalKey(kind);
  const tone = ATTENTION_TONES[kind];
  if (isDismissed(key, fingerprint)) return null;

  return (
    <div
      role="status"
      className={cn(
        'flex items-center gap-2.5 rounded-md border px-4 py-2.5 text-[13px]',
        tone === 'critical'
          ? 'border-critical/30 bg-critical-muted text-critical'
          : 'border-warning/30 bg-warning-muted text-warning',
      )}
    >
      {icon}
      <div className="flex-1">{children}</div>
      <button
        type="button"
        aria-label="Dismiss"
        onClick={() => dismiss(key, fingerprint)}
        // Touch floor: a 14px icon with 4px of padding is a 22px target, and
        // the design system asks for 44px below the lg breakpoint. The icon
        // is centred in the larger target, and the negative margin only
        // applies on a desktop, where the button is small again.
        className="inline-flex cursor-pointer items-center justify-center rounded-sm p-1 opacity-70 transition-opacity duration-150 hover:opacity-100 min-h-11 min-w-11 lg:min-h-0 lg:min-w-0 lg:-m-1"
      >
        <X className="size-3.5" aria-hidden />
      </button>
    </div>
  );
}
