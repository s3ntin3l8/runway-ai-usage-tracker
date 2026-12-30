// Banner dismissals remembered in localStorage. Storage can throw (private mode,
// quota, blocked site data), so every access goes through here.

import { useState } from 'react';

export function readDismissal(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function writeDismissal(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Not persisted: useBannerDismissal still remembers it for the session.
  }
}

export function removeDismissal(key: string): void {
  try {
    localStorage.removeItem(key);
  } catch {
    // Nothing to do: storage is unavailable.
  }
}

/**
 * Dismiss state for a banner. `value` is what gets stored under `key`: `'1'` for a
 * plain flag, or a fingerprint of the condition the user dismissed. A dismissal
 * hides the banner at once, and for as long as the component stays mounted even
 * if storage rejects the write.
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
