// The navigation's view of the Home attention banners: critical kinds only. Uses the
// Home queries, so TanStack Query shares one request between the page and the nav.

import { useSyncExternalStore } from 'react';
import { readDismissal, subscribeDismissals } from '@/lib/bannerDismissal';
import { useCredentialMutes } from '@/lib/credentialMute';
import {
  CRITICAL_KINDS,
  classifyAttention,
  dismissalKey,
  undismissedCritical,
  type AttentionKind,
} from './attention';
import { useCredentialBanners, useFleet } from './queries';

// A string, so the store snapshot is stable until a dismissal actually changes.
const dismissalSnapshot = (): string =>
  JSON.stringify(CRITICAL_KINDS.map((kind) => readDismissal(dismissalKey(kind))));

export function useAttentionBadge(): { count: number; kinds: AttentionKind[] } {
  const fleet = useFleet();
  const credentials = useCredentialBanners();
  const mutedKeys = useCredentialMutes();
  const stored = JSON.parse(
    useSyncExternalStore(subscribeDismissals, dismissalSnapshot),
  ) as (string | null)[];
  const { kinds } = classifyAttention({
    credentials: credentials.data,
    fleet: fleet.data?.fleet,
    mutedKeys,
  });
  const active = undismissedCritical(kinds, (kind) => stored[CRITICAL_KINDS.indexOf(kind)]);
  return { count: active.length, kinds: active };
}
