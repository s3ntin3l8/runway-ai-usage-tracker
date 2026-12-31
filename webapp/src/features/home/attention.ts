// The Home attention conditions: which of the seven banner kinds are active, how
// critical each one is, and the fingerprint a dismissal is remembered against.
// Pure, so the banners and the navigation indicator read one source of truth.

import type {
  AnomalyEntry,
  CredentialInventory,
  DataHealthReport,
  FleetEntry,
} from '@/api/types';
import { credentialsNeedingAttention } from '@/lib/credentialAttention';
import { cardStale } from '@/lib/quota';

export type AttentionTone = 'critical' | 'warning';

export const ATTENTION_TONES = {
  collection: 'critical',
  unmapped: 'critical',
  'source-blocked': 'critical',
  credentials: 'critical',
  anomalies: 'warning',
  'alert-channel': 'warning',
  'data-health': 'warning',
} as const satisfies Record<string, AttentionTone>;

export type AttentionKind = keyof typeof ATTENTION_TONES;

export const CRITICAL_KINDS = (Object.keys(ATTENTION_TONES) as AttentionKind[]).filter(
  (kind) => ATTENTION_TONES[kind] === 'critical',
);

export const dismissalKey = (kind: AttentionKind): string => `runway:banner-dismissed:${kind}`;

const fingerprintOf = (parts: string[]): string => [...parts].sort().join('|');

export interface AttentionInput {
  credentials?: CredentialInventory | undefined;
  anomalies?: AnomalyEntry[] | undefined;
  fleet?: FleetEntry[] | undefined;
  dataHealth?: DataHealthReport | undefined;
  /** Credential sources muted on this browser; read from storage when omitted. */
  mutedKeys?: ReadonlySet<string> | undefined;
}

export interface AttentionState {
  active: boolean;
  /** False while the data is missing or unconfirmed: not the same as "resolved". */
  loaded: boolean;
  fingerprint: string;
}

export function classifyAttention({
  credentials,
  anomalies,
  fleet,
  dataHealth,
  mutedKeys,
}: AttentionInput) {
  const unhealthy = credentialsNeedingAttention(credentials, mutedKeys);
  const blocked = credentials?.blocked_collection ?? [];
  // A credential source a machine could not read only matters while its provider is
  // dark: when another source covers the provider, the locked store is worth knowing
  // about but not worth a banner.
  const blockedSources = (credentials?.blocked_sources ?? []).filter((s) => !s.collecting);
  const spikes = anomalies ?? [];
  const failing = (fleet ?? []).filter((e) => {
    const cards = [e.critical_gauge, ...(e.secondary_limits ?? [])];
    return cards.some((c) => c != null && cardStale(c));
  });
  const dataHealthErrors = (dataHealth?.checks ?? []).filter(
    (c) => c.severity === 'error' && c.total_count > 0,
  );
  // Not a repair, so it has its own banner (and its own link) instead of the generic one.
  const noAlertChannel = (dataHealth?.checks ?? []).some(
    (c) => c.check_id === 'alert_channels' && c.total_count > 0,
  );

  // `loaded` guards the first render (data still undefined), which must not read as
  // "problem resolved". Stale and unknown sources leave recovery unconfirmed.
  const credentialsSettled =
    credentials !== undefined &&
    credentials.providers.every((provider) =>
      provider.accounts.every((account) =>
        account.sources.every((source) => source.status !== 'stale' && source.status !== 'unknown'),
      ),
    );
  const healthLoaded = dataHealth !== undefined && !dataHealth.scanning;
  // Anomalies are per-day, so the date is part of the fingerprint: tomorrow's spike re-shows.
  const today = new Date().toLocaleDateString('en-CA');

  const kinds: Record<AttentionKind, AttentionState> = {
    collection: {
      active: failing.length > 0,
      loaded: fleet !== undefined,
      fingerprint: fingerprintOf(failing.map((e) => `${e.provider_id}/${e.account_id}`)),
    },
    unmapped: {
      active: blocked.length > 0,
      loaded: credentials !== undefined,
      fingerprint: fingerprintOf(
        blocked.map((b) => `${b.sidecar_id}/${b.provider_id}/${b.credential_origin}`),
      ),
    },
    'source-blocked': {
      active: blockedSources.length > 0,
      loaded: credentials !== undefined,
      // The reason is part of the fingerprint: a store that becomes readable and locks
      // again is a new problem and should re-show a banner dismissed for the old state.
      fingerprint: fingerprintOf(
        blockedSources.map(
          (s) => `${s.sidecar_id}/${s.provider_id}/${s.source_store}/${s.reason}`,
        ),
      ),
    },
    credentials: {
      active: unhealthy.length > 0,
      loaded: credentialsSettled,
      // A dismissal sticks across status and label changes for the same set of sources.
      fingerprint: fingerprintOf([
        ...new Set(unhealthy.map((c) => `${c.provider}/${c.accountId}/${c.sourceId}`)),
      ]),
    },
    anomalies: {
      active: spikes.length > 0,
      loaded: anomalies !== undefined,
      fingerprint: `${today}:${fingerprintOf(
        spikes.map((a) => `${a.provider_id}/${a.account_id}/${a.model_id}`),
      )}`,
    },
    'alert-channel': { active: noAlertChannel, loaded: healthLoaded, fingerprint: 'no-channel' },
    'data-health': {
      active: dataHealthErrors.length > 0,
      loaded: healthLoaded,
      // A check can gain or lose findings while it still reports an error.
      fingerprint: fingerprintOf(dataHealthErrors.map((c) => `${c.check_id}:${c.total_count}`)),
    },
  };

  return { kinds, failing, unhealthy, blocked, blockedSources, spikes, dataHealthErrors };
}

/** Active critical kinds whose current fingerprint has not been dismissed. */
export function undismissedCritical(
  kinds: Record<AttentionKind, AttentionState>,
  dismissed: (kind: AttentionKind) => string | null,
): AttentionKind[] {
  return CRITICAL_KINDS.filter(
    (kind) => kinds[kind].active && dismissed(kind) !== kinds[kind].fingerprint,
  );
}
