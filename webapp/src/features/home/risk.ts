// Risk model for the home screen: joins /usage/fleet (current gauge state)
// with /usage/forecast (trajectory) and answers two questions per account:
// "which window needs me most?" (the ranking) and "can I still use it?" (the
// used-up state). The ranking itself is rankWindows() in lib/quota.ts, which the
// provider page shares.

import type { FleetEntry, ForecastEntry, LimitCard } from '@/api/types';
import { maskAccountId } from '@/lib/accountDisplay';
import { providerFamilyId } from '@/lib/providerFamilies';
import {
  cardKind,
  cardStale,
  compareUrgency,
  isUsedUp,
  rankWindows,
  type QuotaStatus,
  type RiskLevel,
  type RiskWindow,
} from '@/lib/quota';

export type { RiskWindow };

// An account nobody can use right now, and the window it waits for.
export interface UsedUpState {
  card: LimitCard;
  returnAt: string | null; // null when the provider gives no reset time
}

export interface RiskItem {
  key: string; // `${provider_id}:${account_id}`
  entry: FleetEntry;
  windows: RiskWindow[]; // every window, most urgent first; never empty
  lead: RiskWindow; // windows[0], the one the card features
  level: RiskLevel; // the lead window's level
  usedUp: UsedUpState | null;
  // The account's name, only when the provider has several accounts to tell apart.
  accountName: string | null;
}

// Compute the per-account forecasts keyed on (provider_id, account_id) so we
// can look them up without rescanning the full list per-card.
function accountForecasts(
  entry: FleetEntry,
  forecasts: ForecastEntry[],
): ForecastEntry[] {
  return forecasts.filter(
    (f) => f.provider_id === entry.provider_id && f.account_id === entry.account_id,
  );
}

// The part of an account a window limits: one model, one pool, or ('') all of
// it. Kimi labels its account-wide monthly pool "total".
export function windowScope(card: LimitCard, providerId: string): string {
  const model = card.model_id ?? '';
  const variant =
    providerId === 'kimi_coding' && card.variant === 'total' ? '' : (card.variant ?? '');
  return model || variant ? `${model}|${variant}` : '';
}

export const resetTime = (card: LimitCard): number | null => {
  const time = card.reset_at ? Date.parse(card.reset_at) : NaN;
  return Number.isNaN(time) ? null : time;
};

// The used-up window a scope waits for: the one that resets last. A window
// without a reset time wins, because then nobody knows when the scope is back.
export function lastToReset(cards: LimitCard[]): LimitCard {
  return cards.reduce((last, card) => {
    const a = resetTime(last);
    const b = resetTime(card);
    if (a === null) return last;
    return b === null || b > a ? card : last;
  });
}

/**
 * Whether nothing in the account can be used, and when it comes back.
 *
 * True when a window covering the whole account is used up, or when every
 * scope (model or pool) has a used-up window. Anything doubtful counts as
 * usable: a provider that still works must never be shown as used up.
 */
function usedUpState(entry: FleetEntry): UsedUpState | null {
  const scopes = new Map<string, LimitCard[]>();
  for (const card of [entry.critical_gauge, ...entry.secondary_limits]) {
    // Balances and plain token counts are not a quota that can block.
    if (cardKind(card) !== 'quota' && !card.is_unlimited) continue;
    const scope = windowScope(card, entry.provider_id);
    scopes.set(scope, [...(scopes.get(scope) ?? []), card]);
  }
  const blocking = (cards: LimitCard[]) =>
    cards.filter((card) => isUsedUp(card) && !cardStale(card));

  const accountWide = blocking(scopes.get('') ?? []);
  if (accountWide.length > 0) {
    const card = lastToReset(accountWide);
    return { card, returnAt: card.reset_at ?? null };
  }

  const perScope = [...scopes.values()].map(blocking);
  if (perScope.length === 0 || perScope.some((cards) => cards.length === 0)) return null;
  // One scope coming back is enough to work again, so the earliest one counts.
  const card = perScope
    .map(lastToReset)
    .reduce((first, next) =>
      (resetTime(next) ?? Infinity) < (resetTime(first) ?? Infinity) ? next : first,
    );
  return { card, returnAt: card.reset_at ?? null };
}

// A meaningful label or a non-default account id; null when there is neither.
function accountName(entry: FleetEntry): string | null {
  return (
    entry.critical_gauge.account_label ??
    (entry.account_id && entry.account_id !== 'default' ? maskAccountId(entry.account_id) : null)
  );
}

export function buildRiskItems(fleet: FleetEntry[], forecasts: ForecastEntry[]): RiskItem[] {
  return fleet.map((entry) => {
    const acctForecasts = accountForecasts(entry, forecasts);
    const windows = rankWindows([entry.critical_gauge, ...entry.secondary_limits], acctForecasts);
    const lead = windows[0];
    const severalAccounts =
      fleet.filter((other) => other.provider_id === entry.provider_id).length > 1;
    return {
      key: `${entry.provider_id}:${entry.account_id}`,
      entry,
      windows,
      lead,
      level: lead.level,
      usedUp: usedUpState(entry),
      accountName: severalAccounts ? accountName(entry) : null,
    };
  });
}

/**
 * The status dot of a provider card: the worse of the lead window's usage and
 * its forecast, so a card sorted to the front for its forecast does not carry
 * a green dot.
 */
export function providerStatus(item: RiskItem): QuotaStatus {
  const { card, status } = item.lead;
  if (item.level !== 'ok') return item.level;
  // A spend card has no derivable percentage, so cardStatus returns
  // 'unknown'. Prefer 'ok' when there is real data, so the dot is not
  // always grey.
  if (
    cardKind(card) === 'spend' &&
    status === 'unknown' &&
    (card.used_value != null || card.health === 'good')
  ) {
    return 'ok';
  }
  return status;
}

// Used-up accounts, soonest back first; an unknown return time goes last.
export function usedUpItems(items: RiskItem[]): RiskItem[] {
  const time = (item: RiskItem) =>
    item.usedUp?.returnAt ? Date.parse(item.usedUp.returnAt) : Infinity;
  return items
    .filter((item) => item.usedUp !== null)
    .sort((a, b) => (time(a) === time(b) ? 0 : time(a) - time(b)));
}

// Most urgent first; equal items keep the order they came in.
export function byUrgency(items: RiskItem[]): RiskItem[] {
  return [...items].sort((a, b) => compareUrgency(a.lead, b.lead));
}

/**
 * The full account order after a drag that only moved the visible cards.
 * Accounts outside the grid (used up right now) keep their position, so a
 * drag never drops them from the saved order.
 */
export function mergeVisibleOrder(allKeys: string[], visibleKeys: string[]): string[] {
  const visible = new Set(visibleKeys);
  const next = visibleKeys.values();
  return allKeys.map((key) => (visible.has(key) ? (next.next().value ?? key) : key));
}

// Apply the saved account order; without one, the provider order from Settings.
// Unknown entries go to the end in their server order.
export function applyLayoutOrder(
  items: RiskItem[],
  accountOrder: string[] | undefined,
  providerOrder?: string[],
): RiskItem[] {
  const byAccount = !!accountOrder?.length;
  const order = byAccount ? accountOrder : (providerOrder ?? []).map(providerFamilyId);
  if (order.length === 0) return items;
  // Two providers can share a family; the first one sets its place.
  const rank = new Map<string, number>();
  order.forEach((key, i) => {
    if (!rank.has(key)) rank.set(key, i);
  });
  const rankOf = (item: RiskItem) =>
    rank.get(byAccount ? item.key : providerFamilyId(item.entry.provider_id)) ?? order.length;
  return [...items].sort((a, b) => rankOf(a) - rankOf(b));
}
