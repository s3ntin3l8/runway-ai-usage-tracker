// Timezone resolution + formatting helpers (port of frontend/js/utils/tz.js).
//
// Resolution chain (highest priority first):
//   1. SystemConfig.user_timezone — explicit dashboard-side override
//   2. backend TZ env var          — deployment-level default (Docker, etc.)
//   3. browser auto-detect         — Intl.DateTimeFormat()
//
// The first two come from /api/v1/system/app-config, fetched at boot (the v1
// UI received them via an inline <script> injection; fetching instead lets
// the server drop 'unsafe-inline' from script-src).

interface TzConfig {
  user_timezone?: string | null;
  env_timezone?: string | null;
}

let config: TzConfig = {};
let cached: string | null = null;

export function setTzConfig(cfg: TzConfig): void {
  config = { ...config, ...cfg };
  cached = null;
}

export function getUserTz(): string {
  if (cached) return cached;
  cached =
    config.user_timezone ||
    config.env_timezone ||
    Intl.DateTimeFormat().resolvedOptions().timeZone ||
    'UTC';
  return cached;
}

/** Convert a YYYY-MM-DD calendar date to its UTC instant at local midnight. */
export function localDateStartISO(date: string, timeZone = getUserTz()): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
  if (!match) throw new RangeError(`Invalid calendar date: ${date}`);
  const [, year, month, day] = match.map(Number);
  const target = Date.UTC(year, month - 1, day);
  let guess = target;
  const formatter = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  });
  // The bounded refinement handles DST offsets; for a historically skipped
  // local calendar date, return the final estimate after the fixed cap.
  for (let i = 0; i < 3; i += 1) {
    const parts = formatter.formatToParts(new Date(guess));
    const values = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
    const wallClock = Date.UTC(
      Number(values.year), Number(values.month) - 1, Number(values.day),
      Number(values.hour), Number(values.minute), Number(values.second),
    );
    const next = target - (wallClock - guess);
    if (next === guess) break;
    guess = next;
  }
  return new Date(guess).toISOString();
}

/** Advance an ISO calendar date by one day without applying a 24-hour duration. */
export function nextCalendarDate(date: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
  if (!match) throw new RangeError(`Invalid calendar date: ${date}`);
  const [, year, month, day] = match.map(Number);
  return new Date(Date.UTC(year, month - 1, day + 1)).toISOString().slice(0, 10);
}

// Format helpers — always pass `timeZone` so the result is deterministic
// regardless of how the browser parses the input string.

export function formatLocalDateTime(
  iso: string | null | undefined,
  opts: Intl.DateTimeFormatOptions = {},
): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString([], { timeZone: getUserTz(), ...opts });
}

export function formatLocalDate(
  iso: string | null | undefined,
  opts: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric' },
): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleDateString([], { ...opts, timeZone: getUserTz() });
}

// The English month name of an instant in UTC, for the server's month totals:
// those count UTC months, so the user's timezone could name the wrong one. The
// locale is fixed because the name goes into an English sentence.
export function utcMonthName(iso: string, month: 'long' | 'short' = 'long'): string {
  return new Date(iso).toLocaleDateString('en-US', { month, timeZone: 'UTC' });
}

// The current calendar year + (1-based) month *in the resolved user tz*. Backs
// the `isLiveMonth` check in timeRange.ts (live-month scope gating).
export function currentYearMonth(): { year: number; month: number } {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: getUserTz(),
    year: 'numeric',
    month: 'numeric',
  }).formatToParts(new Date());
  return {
    year: Number(parts.find((p) => p.type === 'year')?.value),
    month: Number(parts.find((p) => p.type === 'month')?.value), // 1-based
  };
}
