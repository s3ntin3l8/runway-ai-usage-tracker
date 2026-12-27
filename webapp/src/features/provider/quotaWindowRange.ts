import type { LimitCard } from '@/api/types';

interface DateRange {
  since: string;
  until: string;
}

const HOUR = 3_600_000;
const MINUTE = 60_000;

// Mirrors WINDOW_DURATION in app/services/window_closer.py, which
// tests/unit/test_window_length_parity.py checks. Other window types
// have no known length, there or here.
const WINDOW_LENGTH: Record<string, number> = {
  session: 5 * HOUR,
  daily: 24 * HOUR,
  weekly: 7 * 24 * HOUR,
  monthly: 30 * 24 * HOUR,
};

/** When a quota window started and when it resets, or null when that is not known. */
export function quotaWindowRange(card: LimitCard): DateRange | null {
  const length = WINDOW_LENGTH[(card.window_type ?? '').toLowerCase()];
  const reset = card.reset_at ? Date.parse(card.reset_at) : NaN;
  if (!length || Number.isNaN(reset)) return null;
  // Providers report the same reset a second earlier or later from one refresh
  // to the next. Whole minutes keep that from being a new request each time.
  const until = Math.round(reset / MINUTE) * MINUTE;
  return {
    since: new Date(until - length).toISOString(),
    until: new Date(until).toISOString(),
  };
}

/** Whether an aggregation the server already sent covers this range. */
export function coversRange(
  range: DateRange,
  aggregation: { window_start: string; window_end: string },
): boolean {
  const near = (a: string, b: string) => Math.abs(Date.parse(a) - Date.parse(b)) <= MINUTE;
  return near(range.since, aggregation.window_start) && near(range.until, aggregation.window_end);
}
