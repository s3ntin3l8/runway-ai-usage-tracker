import { describe, expect, it } from 'vitest';
import type { FleetEntry, ForecastEntry, LimitCard } from '@/api/types';
import { freesUpNext, mostRoom } from './nextUp';
import { buildRiskItems } from './risk';

const NOW = Date.parse('2026-10-15T10:00:00Z');
const inHours = (h: number) => new Date(NOW + h * 3_600_000).toISOString();

const quota = (window_type: string, pct_used: number, o: Partial<LimitCard> = {}): LimitCard => ({
  service_name: 'Quota',
  window_type,
  pct_used,
  reset_at: inHours(24),
  ...o,
});

const account = (provider_id: string, ...cards: LimitCard[]): FleetEntry => ({
  provider_id,
  account_id: 'default',
  critical_gauge: cards[0],
  secondary_limits: cards.slice(1),
});

const items = (fleet: FleetEntry[], forecasts: ForecastEntry[] = []) =>
  buildRiskItems(fleet, forecasts);

const room = (...fleet: FleetEntry[]) =>
  mostRoom(items(fleet)).map((r) => [r.item.entry.provider_id, r.pct, r.part]);

const freesUp = (fleet: FleetEntry[], forecasts: ForecastEntry[] = []) =>
  freesUpNext(items(fleet, forecasts), NOW).map((f) => [
    f.item.entry.provider_id,
    f.window,
    f.resetAt,
  ]);

describe('mostRoom', () => {
  it('lists the two emptiest accounts by their fullest window', () => {
    expect(
      room(
        account('a', quota('weekly', 50)),
        account('b', quota('weekly', 5), quota('session', 30)),
        account('c', quota('weekly', 20)),
      ),
    ).toEqual([
      ['c', 20, null],
      ['b', 30, null],
    ]);
  });

  it('leaves out an account whose quota is tight or forecast to run out', () => {
    const fleet = [account('hot', quota('weekly', 80)), account('soon', quota('weekly', 10))];
    const forecast: ForecastEntry = {
      provider_id: 'soon',
      account_id: 'default',
      status: 'risk',
      window_type: 'weekly',
      projected_pct: 100,
    };
    expect(mostRoom(items(fleet, [forecast]))).toEqual([]);
  });

  it.each([
    ['outdated numbers', quota('weekly', 10, { stale: true })],
    ['a failing collector', quota('weekly', 10, { error_type: 'auth' })],
    ['a used-up window', quota('weekly', 100)],
    ['no percentage', quota('weekly', 0, { pct_used: null, unit_type: 'currency' })],
  ])('leaves out an account with %s', (_name, card) => {
    expect(room(account('a', card))).toEqual([]);
  });

  it('ignores a prepaid balance, but not a quota counted in dollars', () => {
    const dollars = { unit_type: 'currency', pct_used: null, used_value: 0, limit_value: 20 };
    const balance = quota('rolling', 0, { ...dollars, variant: 'Balance', reset_at: null });
    expect(room(account('a', balance))).toEqual([]);
    // Neither the account's only room nor a part of it.
    const sonnet = quota('weekly', 90, { model_id: 'sonnet' });
    expect(room(account('a', quota('weekly', 30), sonnet, balance))).toEqual([]);
    expect(room(account('a', quota('session', 0, { ...dollars, used_value: 5 })))).toEqual([
      ['a', 25, null],
    ]);
  });

  it('names the pool when another pool of the account is tight', () => {
    expect(
      room(
        account(
          'a',
          quota('weekly', 100, { variant: 'frontier' }),
          quota('weekly', 20, { variant: 'gemini' }),
          quota('session', 35, { variant: 'gemini' }),
        ),
      ),
    ).toEqual([['a', 35, 'Gemini']]);
  });

  it.each([
    ['a model', { model_id: 'gemini-flash' }, 'Gemini Flash'],
    // The hash tells two unmapped pools apart; the card's own name is readable.
    ['an unmapped pool', { variant: 'argon-1a2b3c', service_name: 'Argon' }, 'Argon'],
  ])('names %s that has room', (_name, o, part) => {
    const tight = quota('weekly', 90, { variant: 'frontier' });
    expect(room(account('a', tight, quota('weekly', 20, o)))).toEqual([['a', 20, part]]);
  });

  it('counts an account-wide window against a pool, and a tight one against all of them', () => {
    const pools = [
      quota('weekly', 90, { variant: 'frontier' }),
      quota('weekly', 20, { variant: 'gemini' }),
    ];
    expect(room(account('a', ...pools, quota('monthly', 40)))).toEqual([['a', 40, 'Gemini']]);
    expect(room(account('a', ...pools, quota('monthly', 90)))).toEqual([]);
  });
});

describe('freesUpNext', () => {
  it('lists tight quotas only, soonest reset first, three at most', () => {
    expect(
      freesUp([
        account('late', quota('weekly', 80, { reset_at: inHours(90) })),
        account('calm', quota('session', 20, { reset_at: inHours(1) })),
        account('soon', quota('weekly', 95, { reset_at: inHours(5) })),
        account('mid', quota('weekly', 80, { reset_at: inHours(50) })),
        account('last', quota('weekly', 99, { reset_at: inHours(200) })),
      ]).map(([provider]) => provider),
    ).toEqual(['soon', 'mid', 'late']);
  });

  it('leaves out a used-up account: its own section says when it is back', () => {
    expect(freesUp([account('a', quota('weekly', 100))])).toEqual([]);
  });

  it('waits for the later window when two block the same pool', () => {
    expect(
      freesUp([
        account(
          'a',
          quota('session', 100, { variant: 'frontier', reset_at: inHours(2) }),
          quota('weekly', 100, { variant: 'frontier', reset_at: inHours(40) }),
          quota('weekly', 10, { variant: 'gemini' }),
        ),
      ]),
    ).toEqual([['a', 'Weekly · Frontier', inHours(40)]]);
  });

  it.each([
    ['is outdated', { stale: true }],
    ['has no reset time', { reset_at: null }],
    ['has already reset', { reset_at: inHours(-1) }],
  ])('leaves out a quota that %s', (_name, o) => {
    expect(freesUp([account('a', quota('weekly', 90, o))])).toEqual([]);
  });

  it('gives no time when one of the blocking windows has none', () => {
    expect(
      freesUp([
        account(
          'a',
          quota('session', 100, { variant: 'frontier', reset_at: inHours(2) }),
          quota('weekly', 100, { variant: 'frontier', reset_at: null }),
          quota('weekly', 10, { variant: 'gemini' }),
        ),
      ]),
    ).toEqual([]);
  });
});
