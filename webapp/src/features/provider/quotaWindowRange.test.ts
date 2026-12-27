import { describe, expect, it } from 'vitest';
import { coversRange, quotaWindowRange } from './quotaWindowRange';
import { limitCard } from './test-fixtures';

const range = (window_type: string, reset_at: string | null) =>
  quotaWindowRange(limitCard({ window_type, reset_at }));

describe('quotaWindowRange', () => {
  it.each([
    ['session', '2026-06-08T07:00:00.000Z'],
    ['daily', '2026-06-07T12:00:00.000Z'],
    ['weekly', '2026-06-01T12:00:00.000Z'],
    ['monthly', '2026-05-09T12:00:00.000Z'],
  ])('counts a %s window back from its reset', (type, since) => {
    expect(range(type, '2026-06-08T12:00:00Z')).toEqual({
      since,
      until: '2026-06-08T12:00:00.000Z',
    });
  });

  it('is the same range when the reported reset is a second off', () => {
    expect(range('weekly', '2026-06-08T11:59:59.4Z')).toEqual(
      range('weekly', '2026-06-08T12:00:00.6Z'),
    );
  });

  it('is unknown without a reset or a known length', () => {
    expect(range('session', null)).toBeNull();
    expect(range('session', 'soon')).toBeNull();
    expect(range('weekly_sonnet', '2026-06-08T12:00:00Z')).toBeNull();
    expect(quotaWindowRange(limitCard({ window_type: undefined }))).toBeNull();
  });
});

describe('coversRange', () => {
  const weekly = range('weekly', '2026-06-08T12:00:00Z')!;
  it('accepts the same window and refuses another one', () => {
    const window = (window_start: string, window_end: string) => ({ window_start, window_end });
    expect(
      coversRange(weekly, window('2026-06-01T12:00:01+00:00', '2026-06-08T12:00:01+00:00')),
    ).toBe(true);
    // Same length, another reset: a second pool.
    expect(coversRange(weekly, window('2026-06-01T18:00:00Z', '2026-06-08T18:00:00Z'))).toBe(false);
    // Same reset, another length.
    expect(coversRange(weekly, window('2026-06-08T07:00:00Z', '2026-06-08T12:00:00Z'))).toBe(false);
  });
});
