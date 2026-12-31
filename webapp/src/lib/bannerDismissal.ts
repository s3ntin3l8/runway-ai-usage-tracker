// Banner dismissals remembered in localStorage. Storage can throw (private mode,
// quota, blocked site data), so every access goes through here.

import { useState } from 'react';

// Dismissals storage refused to keep, so every reader still agrees for this page's life.
const unpersisted = new Map<string, string>();
const listeners = new Set<() => void>();
const notify = (): void => listeners.forEach((listener) => listener());

/** Be told when a dismissal is written or removed (for `useSyncExternalStore`). */
export function subscribeDismissals(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function readDismissal(key: string): string | null {
  const kept = unpersisted.get(key);
  if (kept !== undefined) return kept;
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function writeDismissal(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
    unpersisted.delete(key);
  } catch {
    // Not persisted: remembered in memory until the page is reloaded.
    unpersisted.set(key, value);
  }
  notify();
}

export function removeDismissal(key: string): void {
  unpersisted.delete(key);
  try {
    localStorage.removeItem(key);
  } catch {
    // Nothing to do: storage is unavailable.
  }
  notify();
}

/**
 * Dismiss state for a banner. `value` is what gets stored under `key`: `'1'` for a
 * plain flag, or a fingerprint of the condition the user dismissed. A dismissal
 * hides the banner at once, and until the page is reloaded even if storage
 * rejects the write.
 */
export function useBannerDismissal() {
  const [session, setSession] = useState<ReadonlyMap<string, string>>(() => new Map());

  const isDismissed = (key: string, value = '1'): boolean =>
    session.get(key) === value || readDismissal(key) === value;

  const dismiss = (key: string, value = '1'): void => {
    writeDismissal(key, value);
    setSession((prev) => new Map(prev).set(key, value));
  };

  return { isDismissed, dismiss };
}
