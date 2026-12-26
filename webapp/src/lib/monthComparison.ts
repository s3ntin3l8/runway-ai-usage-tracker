// This month against last month, worded for a tile: the change goes next to the
// value, what it is measured against below it.

import type { PreviousMonth } from '@/api/types';
import { formatCost } from '@/lib/format';
import { utcMonthName } from '@/lib/tz';

export interface MonthChange {
  direction: 'up' | 'down' | 'same';
  amount: string; // "143%"; empty when the direction is "same"
  against: string; // "vs 1–25 Nov"
}

function change(current: number, previous: number): Pick<MonthChange, 'direction' | 'amount'> {
  const ratio = current / previous;
  const pct = Math.round((ratio - 1) * 100);
  if (pct === 0) return { direction: 'same', amount: '' };
  // After a nearly empty month the percentage runs into the thousands.
  if (ratio > 10) return { direction: 'up', amount: 'over 10×' };
  return { direction: pct > 0 ? 'up' : 'down', amount: `${Math.abs(pct)}%` };
}

// The same completed days of both months. Names the days, because today is not
// among them. Null when there is nothing to compare with.
export function sameDaysChange(
  previous: PreviousMonth | null | undefined,
  metric: 'cost' | 'tokens',
): MonthChange | null {
  if (!previous || previous.compared_days < 1) return null;
  const [now, before] =
    metric === 'cost'
      ? [previous.cost, previous.previous_cost]
      : [previous.tokens, previous.previous_tokens];
  if (before <= 0) return null;
  const days = previous.compared_days > 1 ? `1–${previous.compared_days}` : '1';
  return {
    ...change(now, before),
    against: `vs ${days} ${utcMonthName(`${previous.month}-01`, 'short')}`,
  };
}

// The projected month against the whole of last month.
export function projectedChange(
  previous: PreviousMonth | null | undefined,
  projected: number,
): MonthChange | null {
  if (!previous || previous.total <= 0) return null;
  return {
    ...change(projected, previous.total),
    against: `vs ${formatCost(previous.total)} in ${utcMonthName(`${previous.month}-01`)}`,
  };
}
