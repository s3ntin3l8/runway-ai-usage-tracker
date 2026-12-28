import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  currentYearMonth,
  formatLocalDate,
  formatLocalDateTime,
  getUserTz,
  localDateStartISO,
  nextCalendarDate,
  setTzConfig,
} from './tz';

// getUserTz() memoizes; setTzConfig() clears the cache, so reset before each
// test to keep them independent.
beforeEach(() => setTzConfig({ user_timezone: null, env_timezone: null }));

describe('getUserTz resolution chain', () => {
  it('prefers the explicit user_timezone', () => {
    setTzConfig({ user_timezone: 'America/New_York', env_timezone: 'Europe/Berlin' });
    expect(getUserTz()).toBe('America/New_York');
  });

  it('falls back to env_timezone when no user override', () => {
    setTzConfig({ user_timezone: null, env_timezone: 'Europe/Berlin' });
    expect(getUserTz()).toBe('Europe/Berlin');
  });

  it('falls back to a non-empty browser/UTC zone when nothing is configured', () => {
    setTzConfig({ user_timezone: null, env_timezone: null });
    expect(getUserTz()).toBeTruthy();
  });

  it('re-resolves after setTzConfig clears the cache', () => {
    setTzConfig({ user_timezone: 'America/New_York' });
    expect(getUserTz()).toBe('America/New_York');
    setTzConfig({ user_timezone: 'Asia/Tokyo' });
    expect(getUserTz()).toBe('Asia/Tokyo');
  });
});

describe('format helpers', () => {
  it('return an em dash for nullish input', () => {
    expect(formatLocalDateTime(null)).toBe('—');
    expect(formatLocalDateTime(undefined)).toBe('—');
    expect(formatLocalDate(null)).toBe('—');
  });

  it('format a known instant in the configured zone', () => {
    setTzConfig({ user_timezone: 'UTC' });
    // 2026-06-13T09:05:00Z
    expect(formatLocalDateTime('2026-06-13T09:05:00Z', { hour: '2-digit', minute: '2-digit' })).toMatch(
      /09[:.]05/,
    );
  });
});

describe('currentYearMonth', () => {
  it('reflects the user tz', () => {
    vi.useFakeTimers();
    // 2026-01-01T02:00Z is still 2025-12-31 in New York (UTC-5).
    vi.setSystemTime(new Date('2026-01-01T02:00:00Z'));
    setTzConfig({ user_timezone: 'America/New_York' });
    expect(currentYearMonth()).toEqual({ year: 2025, month: 12 });
    vi.useRealTimers();
  });
});

describe('calendar date boundaries', () => {
  it('uses local midnight and a calendar-day exclusive bound across DST', () => {
    setTzConfig({ user_timezone: 'Europe/Berlin' });
    expect(localDateStartISO('2026-03-29')).toBe('2026-03-28T23:00:00.000Z');
    expect(nextCalendarDate('2026-03-29')).toBe('2026-03-30');
    expect(localDateStartISO(nextCalendarDate('2026-03-29'))).toBe(
      '2026-03-29T22:00:00.000Z',
    );
  });
});


it('formats dates with the native default locale outside the English test fixture', () => {
  vi.restoreAllMocks();
  setTzConfig({ user_timezone: 'UTC', env_timezone: null });
  const iso = '2026-06-15T12:00:00Z';
  const options = { month: 'short', day: 'numeric' } as const;
  expect(formatLocalDate(iso, options)).toBe(
    new Intl.DateTimeFormat(undefined, { ...options, timeZone: 'UTC' }).format(new Date(iso)),
  );
});


it('reinstalls the English date fixture before the next test', () => {
  expect(vi.isMockFunction(Date.prototype.toLocaleDateString)).toBe(true);
  setTzConfig({ user_timezone: 'UTC', env_timezone: null });
  expect(formatLocalDate('2026-06-15T12:00:00Z', { month: 'short', day: 'numeric' })).toBe('Jun 15');
});
