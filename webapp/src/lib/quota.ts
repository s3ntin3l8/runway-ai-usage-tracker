// Shared quota clustering + status utilities (port of frontend/js/utils/quota.js).
//
// Clustering uses an explicit collector-set `quota_pool_id` rather than
// behavioral similarity. Cards with matching non-null pool_id share a
// physical quota; everything else stands alone. This avoids the
// Gemini-Flash + Gemini-Flash-Lite false-positive trap where two
// independent daily quotas at the same percentage and reset time got
// lumped into a fake "SHARED" pool.

import type { ForecastEntry, ForecastStatus, LimitCard, TokenUsage } from '@/api/types';
import { formatCurrency, formatPct, formatTokens } from '@/lib/format';

export function sameQuota(a: LimitCard, b: LimitCard): boolean {
  return a.quota_pool_id != null && a.quota_pool_id === b.quota_pool_id;
}

export function clusterPools(cards: LimitCard[]): LimitCard[][] {
  const clusters: LimitCard[][] = [];
  const seen = new Set<LimitCard>();
  for (const card of cards) {
    if (seen.has(card)) continue;
    const cluster = [card];
    seen.add(card);
    for (const other of cards) {
      if (seen.has(other)) continue;
      if (sameQuota(card, other)) {
        cluster.push(other);
        seen.add(other);
      }
    }
    clusters.push(cluster);
  }
  return clusters;
}

// Compact display label listing a cluster's model names. Strips "AG: "
// provider prefix noise; truncates to "+N" beyond 2 names.
export function clusterModelLabel(cluster: LimitCard[]): string {
  const names = cluster
    .map((c) => (c.service_name || c.model_id || '').replace(/^AG:\s*/i, ''))
    .filter(Boolean);
  if (names.length <= 2) return names.join(' · ');
  return names.slice(0, 2).join(' · ') + ` +${names.length - 2}`;
}

// --- Status semantics ------------------------------------------------------

export type QuotaStatus = 'critical' | 'warning' | 'ok' | 'unlimited' | 'unknown';

export const CRITICAL_PCT = 90;
export const WARNING_PCT = 70;

// A variant whose last segment is a short hex hash — the collision-proof id
// of a quota pool we do not have an explicit name for.
//
// The shape is the server's contract: `app/services/collectors/antigravity_api.py`
// appends a 6-hex-char sha256 prefix to the pool key of an unmapped quota
// group (`_pool_slug`). Keep both sides in step — if the hash length changes
// there, this pattern stops matching and the chip falls back to showing the
// raw hashed slug.
const HASHED_VARIANT = /-[0-9a-f]{6}$/;

export function statusForPct(pct: number | null | undefined): QuotaStatus {
  if (pct === null || pct === undefined || Number.isNaN(pct)) return 'unknown';
  if (pct >= CRITICAL_PCT) return 'critical';
  if (pct >= WARNING_PCT) return 'warning';
  return 'ok';
}

// Effective percentage: pct_used when the collector provided one, otherwise
// derived from used/limit (many quota cards ship only the raw pair).
export function cardPct(card: LimitCard): number | null {
  if (card.pct_used !== null && card.pct_used !== undefined) return card.pct_used;
  if (
    card.used_value !== null &&
    card.used_value !== undefined &&
    card.limit_value !== null &&
    card.limit_value !== undefined &&
    card.limit_value > 0
  ) {
    return (card.used_value / card.limit_value) * 100;
  }
  return null;
}

// The server calls a window exhausted from this percentage on (EXHAUSTED_PCT in
// app/services/forecast_trend.py), so 99.95% is not "almost used up".
export const USED_UP_PCT = 99.9;

export function isUsedUp(card: LimitCard): boolean {
  return !card.error_type && !card.is_unlimited && (cardPct(card) ?? 0) >= USED_UP_PCT;
}

// The status of where a window will land, as opposed to where it is now.
export function forecastStatus(forecast: ForecastEntry | null): QuotaStatus {
  if (forecast?.status === 'risk' || forecast?.status === 'exhausted') return 'critical';
  if (forecast?.status === 'warn' || forecast?.status === 'near_limit') return 'warning';
  return 'ok';
}

// Card → semantic status token. Precedence: error cards > unlimited >
// collector-asserted health > percentage thresholds.
// Stale cards with a derivable percentage skip the critical health override
// so old-but-valid quota data (and residual pre-#293 baked criticals) don't
// trigger false at-risk alerts for occasionally-used providers — the derived
// pct is the only evidence a baked critical is genuine, and the startup
// scrub cannot rewrite health without an explicit pct_used. Balance cards
// (no derivable pct) retain collector-asserted health even when stale.
// cardStale() reads only the structured fields (stale / collection_failing).
// Residual pre-#293 rows are covered because the startup scrub
// (`_scrub_residual_stale_health`, shipped in the same image as this SPA)
// stamps both flags on them before the first request; the
// "⚠ Collection failing" detail prefix is display-only.
export function cardStale(card: LimitCard): boolean {
  return card.stale === true || card.collection_failing === true;
}

const FAILING_REASON = /^⚠ Collection failing \((.+?)\) — /;

/** Why collection is failing, from the backend's "⚠ Collection failing (<reason>) — " prefix. */
export function failingReason(card: LimitCard): string | null {
  const match = FAILING_REASON.exec(card.detail ?? '');
  return match ? match[1] : null;
}

/**
 * Whether a failure reason points at keep-alive (the backend's "…run the sidecar with --keep-alive
 * (or turn it on in Fleet)…" / "keep-alive is switched on…" wording), so a banner can link
 * straight to the Fleet page where it is switched.
 */
export function reasonMentionsKeepAlive(reason: string | null | undefined): boolean {
  return /keep-alive/i.test(reason ?? '');
}

/** Tooltip for a stale card: the reason when the backend gave one. */
export function staleTitle(card: LimitCard): string {
  if (card.stale_reason === 'no_credential') {
    return 'No credential found — showing cached data';
  }
  const reason = failingReason(card);
  return reason
    ? `Collection failing — ${reason}. Showing cached data`
    : 'Collection failing — showing cached data';
}

export function cardStatus(card: LimitCard): QuotaStatus {
  if (card.error_type) return 'critical';
  if (card.is_unlimited) return 'unlimited';
  if (card.health === 'critical' && !(cardStale(card) && cardPct(card) != null)) return 'critical';
  // Warning is only rewritten when an explicit pct_used contradicts it —
  // spend cards (from_spend → warning at remaining <= $5) ship used/limit
  // with no pct_used, and their derived cardPct must not suppress the
  // collector-asserted warning. Mirrors the backend reconcile/scrub gate.
  // There is no critical analogue: from_spend critical ⇔ derived pct ≥ 100.
  if (
    card.health === 'warning' &&
    !(cardStale(card) && card.pct_used != null && card.pct_used < WARNING_PCT)
  ) {
    return 'warning';
  }
  return statusForPct(cardPct(card));
}

// --- Card kind classification -------------------------------------------

export type CardKind = 'quota' | 'tokens' | 'spend';

// Classify a card by what its hero metric should be:
//   quota  — a percentage (limit_value present, or pct_used derivable)
//   tokens — an absolute token count (is_unlimited, or token unit, no derivable %)
//   spend  — a currency amount (currency-typed, no fixed limit)
// Falls back to 'quota' so unclassifiable cards degrade to the existing '—' gauge.
export function cardKind(card: LimitCard): CardKind {
  if (cardPct(card) != null) return 'quota';
  const ut = card.unit_type;
  if (ut === 'currency' || ut === 'credits' || card.currency) return 'spend';
  if (card.is_unlimited || ut === 'token' || ut === 'tokens' || card.token_usage)
    return 'tokens';
  return 'quota';
}

// Lifetime token total from a card's per-component token_usage, respecting the
// exclude-cache toggle (unlike the pre-aggregated token_usage.total, which always
// excludes cache). Returns null only when token_usage itself is absent — callers
// chain with `??` for their own fallback (e.g. used_value, or a cumulative-bucket
// sum), since a present-but-zero total is a real value, not a missing one.
export function tokenUsageTotal(
  tu: TokenUsage | null | undefined,
  excludeCache = false,
): number | null {
  if (!tu) return null;
  return (
    (tu.input ?? 0) +
    (tu.output ?? 0) +
    (tu.reasoning ?? 0) +
    (excludeCache ? 0 : (tu.cache_read ?? 0) + (tu.cache_create ?? 0))
  );
}

// "weekly" → "Weekly", "session" → "Session"; null for unknown windows.
export function windowLabel(card: LimitCard): string | null {
  const w = card.window_type;
  if (!w || w === 'unknown') return null;
  return w.charAt(0).toUpperCase() + w.slice(1);
}

// Hover tooltip for a quota card: the collector's detail line. Only
// currency-denominated cards carry information the hero percentage does not
// show — e.g. Ollama Cloud's "$0.00 of $2.50 used · refills Nov 12" behind a
// "0%" hero.
export function cardTooltip(card: LimitCard): string | undefined {
  if (!card.detail) return undefined;
  return card.unit_type === 'currency' ? card.detail : undefined;
}

// The hero text of a card: what its big number means. Quota cards show the
// percentage used, token cards the token count, spend cards the money. The
// home grid and the at-risk rail share it so their labels stay consistent —
// a card without a derivable percentage (an exhausted credits balance) must
// not be announced as "— used".
export function cardHeroText(card: LimitCard, excludeCache = false): string {
  const kind = cardKind(card);
  if (kind === 'tokens') {
    const tokens = tokenUsageTotal(card.token_usage, excludeCache) ?? card.used_value ?? null;
    return `${formatTokens(tokens)} tokens used`;
  }
  if (kind === 'spend') {
    const amount =
      card.used_value != null ? formatCurrency(card.used_value, card.currency) : (card.remaining ?? '—');
    return `${amount} ${card.unit ?? ''}`.trimEnd();
  }
  return `${formatPct(cardPct(card))} used`;
}

// Accessible label for a quota hero: the visible hero text plus the detail
// line. A native `title` only fires on hover, so touch and screen-reader
// users would otherwise never reach the dollar breakdown behind the
// percentage. Callers that render the hero inside a role="button" must put
// this on the button — children of a button are presentational, so a nested
// aria-label is never exposed.
export function cardHeroLabel(card: LimitCard, heroText: string): string | undefined {
  const detail = cardTooltip(card);
  if (!detail) return undefined;
  return `${heroText} — ${detail}`;
}

/**
 * The readable name of a quota card, or '' when the card carries none.
 *
 * `service_name` is the label the app shows, but the backend can leave it
 * out, and the rest of the quota code falls back to the model id.
 */
export function cardName(card: LimitCard): string {
  return card.service_name || card.model_id || '';
}

/**
 * The accessible name for a quota gauge.
 *
 * "Claude quota used" — and "Quota used" for a card that carries neither a
 * service name nor a model id. The fallback does not repeat the word: a
 * name built from a name that already says "Quota" would read "Quota quota
 * used".
 */
export function quotaUsedLabel(card: LimitCard): string {
  const name = cardName(card);
  return name ? `${name} quota used` : 'Quota used';
}

// Humanize a model id for display: de-separate and capitalize each word
// ("sonnet" → "Sonnet", "gemini-flash" → "Gemini Flash").
export function modelLabel(modelId: string): string {
  return modelId
    .split(/[-_/]+/)
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');
}

// Match a quota card to its forecast entry from a flat forecasts array.
// Prefer an exact (window_type, variant, model_id) match; fall back to
// window_type alone. Returns null when no matching forecast exists.
// This is the canonical resolver used by the home rail and the provider
// detail panel — both must resolve forecasts the same way.
export function findForecast(card: LimitCard, forecasts: ForecastEntry[]): ForecastEntry | null {
  return (
    forecasts.find(
      (f) =>
        f.window_type === card.window_type &&
        (f.variant ?? null) === (card.variant ?? null) &&
        (f.model_id ?? null) === (card.model_id ?? null),
    ) ??
    forecasts.find((f) => f.window_type === card.window_type) ??
    null
  );
}

// The readable name of a card's quota pool. An unmapped pool (e.g. an
// Antigravity quota group we don't know yet) carries a short hash in its
// variant — it keeps two similarly named pools apart in the database. The
// card's own name is the readable label for it; the hash stays in the key.
function variantLabel(card: LimitCard): string {
  const variant = card.variant ?? '';
  return HASHED_VARIANT.test(variant) && card.service_name
    ? card.service_name
    : variant.charAt(0).toUpperCase() + variant.slice(1);
}

// The model or pool a card is limited to; null for an account-wide window.
// Kimi's account-wide pool "total" is not known here: ask windowScope() in
// features/home/risk.ts first whether the card has a part at all.
export function quotaPartLabel(card: LimitCard): string | null {
  if (card.model_id) return modelLabel(card.model_id);
  return card.variant ? variantLabel(card) : null;
}

// Build the chip label for a card *as if* it had no last-resort name
// safeguard. Used internally to compare what siblings would render, so the
// safeguard only fires when a sibling truly collapses to the same string.
function chipBaseLabel(card: LimitCard, sameWinSiblings: LimitCard[]): string {
  const name = card.service_name || card.model_id || '';
  const win = windowLabel(card);
  const base = win || name || '?';
  if (
    card.model_id &&
    name !== card.model_id &&
    base.toLowerCase() !== card.model_id.toLowerCase() &&
    sameWinSiblings.some((s) => !s.model_id || s.model_id !== card.model_id)
  ) {
    return `${base} · ${modelLabel(card.model_id)}`;
  }
  if (card.variant && sameWinSiblings.some((s) => s.variant !== card.variant)) {
    return `${base} · ${variantLabel(card)}`;
  }
  return base;
}

// Label for a secondary-limit chip. Always prefers the window as the base
// ("Session" / "Weekly" / "Monthly") so the badge doesn't repeat the provider
// name that's already in the card header. When a window is model-scoped (e.g.
// Claude's Sonnet-specific weekly alongside the generic weekly) the base
// would still collapse to "Weekly" for both, so append the model. When
// multiple siblings share the same window_type (e.g. Antigravity's gemini
// session vs frontier session) append the variant to disambiguate. As a
// last-resort safeguard, if after model/variant suffixing a sibling would
// still render the same bare label, append the service_name so the two
// badges don't silently collapse.
export function chipLabel(card: LimitCard, siblings: LimitCard[]): string {
  const name = card.service_name || card.model_id || '';
  const sameWinSiblings = siblings.filter((s) => s.window_type === card.window_type);
  const base = chipBaseLabel(card, sameWinSiblings);
  // Last-resort safeguard: a sibling shares the window_type AND has a
  // different service_name AND would, after all model/variant suffixing,
  // still render identically to this card. No current collector hits this
  // path — the collapse would be silent and confusing.
  if (
    name &&
    base !== name &&
    base !== '?' &&
    sameWinSiblings.some(
      (s) => s.service_name !== name && chipBaseLabel(s, sameWinSiblings) === base,
    )
  ) {
    return `${base} · ${name}`;
  }
  return base;
}

// --- Urgency ranking -------------------------------------------------------
//
// A window is urgent when its gauge is already hot (quota thresholds / low
// positive balance / error card) or its forecast runs out before the reset. A
// reported zero on a spend-only card is ignored.

export type RiskLevel = 'critical' | 'warning' | 'ok';

export interface RiskWindow {
  card: LimitCard;
  forecast: ForecastEntry | null;
  level: RiskLevel; // combined gauge+forecast severity
  status: QuotaStatus; // gauge status only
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
export function compareUrgency(a: RiskWindow, b: RiskWindow): number {
  const score = windowScore(b) - windowScore(a);
  if (score !== 0) return score;
  const [timeA, timeB] = [limitHitTime(a), limitHitTime(b)];
  return timeA === timeB ? 0 : timeA - timeB;
}

// Every window with its forecast, most urgent first. sort() is stable, so equal
// windows keep the order they came in.
export function rankWindows(cards: LimitCard[], forecasts: ForecastEntry[]): RiskWindow[] {
  return cards
    .map((card): RiskWindow => {
      const forecast = findForecast(card, forecasts);
      return { card, forecast, level: windowLevel(card, forecast), status: cardStatus(card) };
    })
    .sort(compareUrgency);
}
