// Risk model for the home screen: joins /usage/fleet (current gauge state)
// with /usage/forecast (trajectory) and answers two questions per account:
// "which window needs me most?" (the ranking) and "can I still use it?" (the
// used-up state).
//
// A window is urgent when its gauge is already hot (quota thresholds / low
// positive balance / error card) or its forecast runs out before the reset. A
// reported zero on a spend-only card is ignored.

import type { FleetEntry, ForecastEntry, ForecastStatus, LimitCard } from '@/api/types';
import { maskAccountId } from '@/lib/accountDisplay';
import {
  cardKind,
  cardPct,
  cardStale,
  cardStatus,
  findForecast,
  isUsedUp,
  type QuotaStatus,
} from '@/lib/quota';

export type RiskLevel = 'critical' | 'warning' | 'ok';

export interface RiskWindow {
  card: LimitCard;
  forecast: ForecastEntry | null;
  level: RiskLevel; // combined gauge+forecast severity
  status: QuotaStatus; // gauge status only
}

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

const FORECAST_SEVERITY: Partial<Record<ForecastStatus, RiskLevel>> = {
  exhausted: 'critical',
  risk: 'critical',
  near_limit: 'warning',
  warn: 'warning',
};

const LEVEL_RANK: Record<RiskLevel, number> = { critical: 2, warning: 1, ok: 0 };

// A balance-only pay-as-you-go card has no quota percentage or configured
// spending cap. A reported zero balance is still useful card information, but
// it should not be treated as quota exhaustion in the home risk rail.
function isZeroBalanceSpendCard(card: LimitCard): boolean {
  if (cardKind(card) !== 'spend' || card.error_type) return false;
  const digits = card.remaining?.match(/\d/g);
  if (!digits || digits.length === 0) return false;
  return digits.every((digit) => digit === '0');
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

// Combined severity for a single window card + its matched forecast.
function windowLevel(card: LimitCard, forecast: ForecastEntry | null): RiskLevel {
  // Keep error cards visible and let genuine forecast signals still qualify.
  // Only suppress health-derived risk for an unbounded spend card at zero.
  const gs = isZeroBalanceSpendCard(card) ? 'unknown' : cardStatus(card);
  let level: RiskLevel = 'ok';
  if (gs === 'critical') level = 'critical';
  else if (gs === 'warning') level = 'warning';
  const forecastLevel = forecast ? (FORECAST_SEVERITY[forecast.status] ?? 'ok') : 'ok';
  if (LEVEL_RANK[forecastLevel] > LEVEL_RANK[level]) level = forecastLevel;
  return level;
}

function windowScore(window: RiskWindow): number {
  return (
    LEVEL_RANK[window.level] * 1000 +
    Math.max(cardPct(window.card) ?? 0, window.forecast?.projected_pct ?? 0)
  );
}

// When the window hits its limit: 0 when it already has, Infinity when no
// forecast says so.
function limitHitTime({ card, forecast }: RiskWindow): number {
  if (isUsedUp(card)) return 0;
  const time = forecast?.projected_limit_hit_at
    ? Date.parse(forecast.projected_limit_hit_at)
    : NaN;
  return Number.isNaN(time) ? Infinity : time;
}

// Most urgent first. Every window that runs out is projected to exactly 100%,
// so the score ties for them and the time decides: the sooner one goes first.
function compareUrgency(a: RiskWindow, b: RiskWindow): number {
  const score = windowScore(b) - windowScore(a);
  if (score !== 0) return score;
  const [timeA, timeB] = [limitHitTime(a), limitHitTime(b)];
  return timeA === timeB ? 0 : timeA - timeB;
}

// The part of an account a window limits: one model, one pool, or ('') all of
// it. Kimi labels its account-wide monthly pool "total".
function windowScope(card: LimitCard, providerId: string): string {
  const model = card.model_id ?? '';
  const variant =
    providerId === 'kimi_coding' && card.variant === 'total' ? '' : (card.variant ?? '');
  return model || variant ? `${model}|${variant}` : '';
}

const resetTime = (card: LimitCard): number | null => {
  const time = card.reset_at ? Date.parse(card.reset_at) : NaN;
  return Number.isNaN(time) ? null : time;
};

// The used-up window a scope waits for: the one that resets last. A window
// without a reset time wins, because then nobody knows when the scope is back.
function lastToReset(cards: LimitCard[]): LimitCard {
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
  const accounts = new Map<string, number>();
  for (const { provider_id } of fleet) accounts.set(provider_id, (accounts.get(provider_id) ?? 0) + 1);
  return fleet.map((entry) => {
    const acctForecasts = accountForecasts(entry, forecasts);
    // sort() is stable, so equal windows keep the server's order and the
    // critical gauge stays in front.
    const windows = [entry.critical_gauge, ...entry.secondary_limits]
      .map((card): RiskWindow => {
        const forecast = findForecast(card, acctForecasts);
        return { card, forecast, level: windowLevel(card, forecast), status: cardStatus(card) };
      })
      .sort(compareUrgency);
    const lead = windows[0];
    return {
      key: `${entry.provider_id}:${entry.account_id}`,
      entry,
      windows,
      lead,
      level: lead.level,
      usedUp: usedUpState(entry),
      accountName: (accounts.get(entry.provider_id) ?? 0) > 1 ? accountName(entry) : null,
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

// Apply the persisted provider_order, appending unknown entries at the end
// in their server order.
export function applyLayoutOrder(items: RiskItem[], order: string[] | undefined): RiskItem[] {
  if (!order || order.length === 0) return items;
  const rank = new Map(order.map((key, i) => [key, i]));
  return [...items].sort((a, b) => {
    const ra = rank.get(a.key) ?? order.length;
    const rb = rank.get(b.key) ?? order.length;
    return ra - rb;
  });
}
