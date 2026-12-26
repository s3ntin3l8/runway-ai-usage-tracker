// Where a quota window is heading, in words. Home and the provider page say it
// the same way.

import { formatLocalDateTime } from '@/lib/tz';
import { forecastStatus, isUsedUp, type QuotaStatus, type RiskWindow } from '@/lib/quota';

// A weekday is only clear within the coming week; later than that needs a date.
function runOutTime(iso: string): string {
  const withinWeek = Date.parse(iso) - Date.now() < 6 * 86_400_000;
  return formatLocalDateTime(
    iso,
    withinWeek
      ? { weekday: 'short', hour: '2-digit', minute: '2-digit' }
      : { month: 'short', day: 'numeric' },
  );
}

export interface WindowOutcome {
  text: string;
  status: QuotaStatus;
}

// Null when there is no forecast to go by.
export function windowOutcome({ card, forecast }: RiskWindow): WindowOutcome | null {
  if (card.error_type) return { text: 'collector error', status: 'critical' };
  // The window's own usage decides, not an "exhausted" forecast: a pool without
  // one of its own borrows a sibling's (see findForecast).
  if (isUsedUp(card)) return { text: 'used up', status: 'critical' };
  if (forecast?.status === 'risk' && forecast.projected_limit_hit_at) {
    return { text: `runs out ${runOutTime(forecast.projected_limit_hit_at)}`, status: 'critical' };
  }
  if (forecast?.projected_pct == null) return null;
  const status = forecastStatus(forecast);
  const pct = Math.round(forecast.projected_pct);
  return {
    // "100%" reads like running out, but without a risk the quota lasts.
    text: pct >= 100 && status !== 'critical' ? 'just lasts until reset' : `${pct}% at reset`,
    status,
  };
}
