// Credential sources whose Home attention the user muted, remembered per browser in
// localStorage. It hides the banner only: collection, health, webhook alerts and the
// Settings status badges are unaffected.

import { useMemo, useSyncExternalStore } from 'react';
import type { CredentialInventory, CredentialSourceView } from '@/api/types';

export const CREDENTIAL_MUTES_KEY = 'runway:credential-mutes';

type SourceIdentity = Pick<CredentialSourceView, 'provider_id' | 'account_id' | 'source_id'>;

/** A JSON tuple, so no character in an id can collide with a delimiter. */
export const credentialMuteKey = (source: SourceIdentity): string =>
  JSON.stringify([source.provider_id, source.account_id, source.source_id]);

// The value storage refused (private mode, quota): it keeps the mutes for the session.
let unsaved: string | null = null;
const listeners = new Set<() => void>();

function readRaw(): string {
  if (unsaved !== null) return unsaved;
  try {
    return localStorage.getItem(CREDENTIAL_MUTES_KEY) ?? '';
  } catch {
    return '';
  }
}

function parse(raw: string): Set<string> {
  try {
    const value: unknown = JSON.parse(raw);
    if (!Array.isArray(value)) return new Set();
    return new Set(value.filter((v): v is string => typeof v === 'string'));
  } catch {
    return new Set();
  }
}

export const readCredentialMutes = (): Set<string> => parse(readRaw());

export function writeCredentialMutes(keys: ReadonlySet<string>): void {
  const raw = JSON.stringify([...keys]);
  try {
    localStorage.setItem(CREDENTIAL_MUTES_KEY, raw);
    unsaved = null;
  } catch {
    unsaved = raw;
  }
  for (const listener of listeners) listener();
}

export function setCredentialMuted(source: SourceIdentity, muted: boolean): void {
  const keys = readCredentialMutes();
  if (muted) keys.add(credentialMuteKey(source));
  else keys.delete(credentialMuteKey(source));
  writeCredentialMutes(keys);
}

/**
 * Forget mutes for sources that are gone or healthy again, so a relapse re-alerts.
 * Any other status, `stale` and `unknown` included, leaves recovery unconfirmed.
 */
export function reconcileCredentialMutes(inventory: CredentialInventory): void {
  const muted = readCredentialMutes();
  if (muted.size === 0) return;
  const keep = new Set<string>();
  for (const provider of inventory.providers) {
    for (const account of provider.accounts) {
      for (const source of account.sources) {
        const key = credentialMuteKey(source);
        if (source.status !== 'valid' && muted.has(key)) keep.add(key);
      }
    }
  }
  if (keep.size !== muted.size) writeCredentialMutes(keep);
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The muted identities, re-rendering the caller when they change. */
export function useCredentialMutes(): ReadonlySet<string> {
  const raw = useSyncExternalStore(subscribe, readRaw);
  return useMemo(() => parse(raw), [raw]);
}
