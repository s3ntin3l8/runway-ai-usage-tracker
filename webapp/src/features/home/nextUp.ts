// What to switch to and what to wait for: the accounts with the most room, and
// the tight quotas that come back first. Built from the same risk items as the
// cards, so the strip never disagrees with them.

import type { LimitCard } from '@/api/types';
import { cardKind, cardPct, cardStale, chipLabel, isUsedUp, quotaPartLabel } from '@/lib/quota';
import { lastToReset, resetTime, windowScope, type RiskItem, type RiskWindow } from './risk';

const MAX_ROOM = 2;
const MAX_FREES_UP = 3;

export interface RoomEntry {
  item: RiskItem;
  pct: number; // of the window that would limit the user first
  part: string | null; // the model or pool, when only that part has room
}

export interface FreesUpEntry {
  item: RiskItem;
  window: string;
  resetAt: string;
}

const label = (card: LimitCard, item: RiskItem) =>
  chipLabel(
    card,
    item.windows.map((w) => w.card),
  );

// Prepaid credit. Claude reports it as $0 used of the balance, so it would read
// as an empty quota for ever. A quota counted in dollars has a reset time.
const isBalance = (card: LimitCard) => card.unit_type === 'currency' && !card.reset_at;

// Null when the account is not one to recommend. Anything doubtful counts as
// no room: outdated numbers, a failing collector, a tight account-wide window.
function room(item: RiskItem): RoomEntry | null {
  if (item.usedUp || item.windows.some(({ card }) => card.error_type || cardStale(card))) {
    return null;
  }
  const windows = item.windows.filter(({ card }) => cardPct(card) != null && !isBalance(card));
  if (windows.length === 0) return null;
  const used = (from: RiskWindow[]) => Math.max(...from.map(({ card }) => cardPct(card) ?? 0));
  if (windows.every((w) => w.level === 'ok')) return { item, pct: used(windows), part: null };

  const scopes = new Map<string, RiskWindow[]>();
  for (const window of windows) {
    const scope = windowScope(window.card, item.entry.provider_id);
    scopes.set(scope, [...(scopes.get(scope) ?? []), window]);
  }
  const accountWide = scopes.get('') ?? [];
  scopes.delete('');
  if (accountWide.some((w) => w.level !== 'ok')) return null;
  const parts = [...scopes.values()]
    .filter((scope) => scope.every((w) => w.level === 'ok'))
    .map((scope) => ({
      item,
      // The account-wide windows limit every part of it.
      pct: used([...scope, ...accountWide]),
      part: quotaPartLabel(scope[0].card),
    }));
  return parts.sort((a, b) => a.pct - b.pct)[0] ?? null;
}

/** The accounts furthest from their limit, emptiest first. */
export function mostRoom(items: RiskItem[]): RoomEntry[] {
  return items
    .map(room)
    .filter((entry) => entry !== null)
    .sort((a, b) => a.pct - b.pct)
    .slice(0, MAX_ROOM);
}

function freesUp(item: RiskItem, now: number): FreesUpEntry | null {
  // The used-up section already says when these are back.
  if (item.usedUp) return null;
  const tight = item.windows.find(
    ({ card, level }) =>
      level !== 'ok' &&
      cardKind(card) === 'quota' &&
      !card.error_type &&
      !cardStale(card) &&
      (resetTime(card) ?? 0) > now,
  );
  if (!tight) return null;
  // A part blocked by two windows is only free once the later one resets.
  const scope = (card: LimitCard) => windowScope(card, item.entry.provider_id);
  const card = isUsedUp(tight.card)
    ? lastToReset(
        item.windows
          .map((w) => w.card)
          .filter((c) => isUsedUp(c) && !cardStale(c) && scope(c) === scope(tight.card)),
      )
    : tight.card;
  return card.reset_at ? { item, window: label(card, item), resetAt: card.reset_at } : null;
}

/** The most urgent tight quota of each account, soonest reset first. */
export function freesUpNext(items: RiskItem[], now = Date.now()): FreesUpEntry[] {
  return items
    .map((item) => freesUp(item, now))
    .filter((entry) => entry !== null)
    .sort((a, b) => Date.parse(a.resetAt) - Date.parse(b.resetAt))
    .slice(0, MAX_FREES_UP);
}
