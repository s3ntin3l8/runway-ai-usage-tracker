import { describe, expect, it } from 'vitest';

import { shortSessionId } from './sessionId';

describe('shortSessionId', () => {
  it('keeps the head of a UUID or a bare hex id', () => {
    expect(shortSessionId('a'.repeat(32))).toBe('aaaaaaaa');
    expect(shortSessionId('3f2b9c1e-4d5a-4b6c-8d7e-9a0b1c2d3e4f')).toBe('3f2b9c1e');
  });

  it('shows the tail of an id whose head every session shares', () => {
    expect(shortSessionId('hermes-run-20261220-aabbccdd')).toBe('aabbccdd');
    expect(shortSessionId('ses_0123456789abcdef')).toBe('89abcdef');
  });

  it('shows the tail of Hermes dated and cron ids, whose head is a date', () => {
    expect(shortSessionId('20260618_195518_1e97e822')).toBe('1e97e822');
    expect(shortSessionId('cron_0a1b2c3d4e5f_20260618_090004')).toBe('8_090004');
  });

  it('returns a short id unchanged', () => {
    expect(shortSessionId('abc123')).toBe('abc123');
    expect(shortSessionId('')).toBe('');
  });
});
