import { describe, expect, it } from 'vitest';
import type { FleetEntry, ForecastEntry, LimitCard } from '@/api/types';
import {
  applyLayoutOrder,
  buildRiskItems,
  byUrgency,
  mergeVisibleOrder,
  providerStatus,
  usedUpItems,
} from './risk';

const entry = (provider: string, pct: number | null, account = 'default'): FleetEntry => ({
  provider_id: provider,
  account_id: account,
  critical_gauge: { service_name: provider, pct_used: pct },
  secondary_limits: [],
});

// FleetEntry with multiple windows: a calm high-% Monthly critical_gauge and a
// risky lower-% Session secondary — mirrors the real OpenCode scenario.
const multiWindowEntry = (provider: string, account = 'default'): FleetEntry => ({
  provider_id: provider,
  account_id: account,
  critical_gauge: { service_name: provider, pct_used: 61, window_type: 'monthly' },
  secondary_limits: [
    { service_name: provider, pct_used: 57, window_type: 'session' },
    { service_name: provider, pct_used: 22, window_type: 'weekly' },
  ],
});

const forecast = (
  provider: string,
  status: ForecastEntry['status'],
  projected = 100,
  window_type?: string,
): ForecastEntry => ({
  provider_id: provider,
  account_id: 'default',
  status,
  projected_pct: projected,
  ...(window_type ? { window_type } : {}),
});

describe('buildRiskItems', () => {
  it('flags hot gauges by threshold', () => {
    const items = buildRiskItems([entry('a', 95), entry('b', 75), entry('c', 20)], []);
    expect(items.map((i) => i.level)).toEqual(['critical', 'warning', 'ok']);
  });

  it('escalates a calm gauge when the forecast projects exhaustion', () => {
    const items = buildRiskItems([entry('a', 40)], [forecast('a', 'risk', 120)]);
    expect(items[0].level).toBe('critical');
    expect(items[0].lead.forecast?.status).toBe('risk');
  });

  it('never downgrades a hot gauge because the forecast is calm', () => {
    const items = buildRiskItems([entry('a', 95)], [forecast('a', 'warn', 60)]);
    expect(items[0].level).toBe('critical');
  });

  it('features the session window when it has a risk forecast, even though monthly has higher pct', () => {
    // OpenCode scenario: Monthly 61% (critical_gauge, highest %), Session 57%
    // (secondary), Weekly 22%. Only Session has a risk forecast.
    const sessionForecast = forecast('oc', 'risk', 120, 'session');
    const monthlyForecast = forecast('oc', 'stable', 72, 'monthly');
    const items = buildRiskItems(
      [multiWindowEntry('oc')],
      [sessionForecast, monthlyForecast],
    );
    const item = items[0];

    // Lead window should be Session, not Monthly
    expect(item.lead.card.window_type).toBe('session');
    // The badge forecast matches the lead window
    expect(item.lead.forecast?.window_type).toBe('session');
    expect(item.lead.forecast?.status).toBe('risk');
    // Entry-level severity is still critical (driven by session forecast)
    expect(item.level).toBe('critical');
    // The gauge status stays about usage: 57% is fine, the forecast is not
    expect(item.lead.status).toBe('ok');
    // The rest follow, most urgent first
    expect(item.windows.map((w) => w.card.window_type)).toEqual(['session', 'monthly', 'weekly']);
  });

  it('keeps monthly as lead when it is the hot gauge and session is calm', () => {
    // If monthly is 92% (hot gauge) and session is calm, monthly should lead.
    const hotEntry: FleetEntry = {
      provider_id: 'p',
      account_id: 'default',
      critical_gauge: { service_name: 'p', pct_used: 92, window_type: 'monthly' },
      secondary_limits: [
        { service_name: 'p', pct_used: 30, window_type: 'session' },
      ],
    };
    const items = buildRiskItems([hotEntry], [forecast('p', 'stable', 50, 'session')]);
    expect(items[0].lead.card.window_type).toBe('monthly');
    expect(items[0].level).toBe('critical');
  });

  it('does not treat a zero-balance, spend-only pay-as-you-go card as urgent', () => {
    const openrouter: FleetEntry = {
      provider_id: 'openrouter',
      account_id: 'default',
      critical_gauge: {
        service_name: 'OpenRouter',
        remaining: '$0.00',
        used_value: 0,
        limit_value: 0,
        unit_type: 'currency',
        currency: 'USD',
        health: 'critical',
      },
      secondary_limits: [],
    };
    const deepseek: FleetEntry = {
      provider_id: 'deepseek',
      account_id: 'default',
      critical_gauge: {
        service_name: 'DeepSeek',
        remaining: 'USD 0.00',
        unit_type: 'currency',
        currency: 'USD',
        health: 'critical',
      },
      secondary_limits: [],
    };

    const items = buildRiskItems([openrouter, deepseek], []);
    expect(items.map((item) => item.level)).toEqual(['ok', 'ok']);
    expect(usedUpItems(items)).toEqual([]);
  });

  it('keeps a low positive balance at risk', () => {
    const lowBalance: FleetEntry = {
      provider_id: 'payg',
      account_id: 'default',
      critical_gauge: {
        service_name: 'Pay as you go',
        remaining: '$3.00',
        unit_type: 'currency',
        currency: 'USD',
        health: 'warning',
      },
      secondary_limits: [],
    };

    expect(buildRiskItems([lowBalance], [])[0].level).toBe('warning');
  });

  it('keeps health-based risk when a spend card has no numeric balance', () => {
    const unknownBalance: FleetEntry = {
      provider_id: 'payg',
      account_id: 'default',
      critical_gauge: {
        service_name: 'Pay as you go',
        remaining: '',
        unit_type: 'currency',
        currency: 'USD',
        health: 'critical',
      },
      secondary_limits: [],
    };

    expect(buildRiskItems([unknownBalance], [])[0].level).toBe('critical');
  });

  it('preserves risk for a fixed spending cap and for collection errors', () => {
    const cappedSpend: FleetEntry = {
      provider_id: 'capped',
      account_id: 'default',
      critical_gauge: {
        service_name: 'Capped spend',
        remaining: '$0.00',
        used_value: 100,
        limit_value: 100,
        pct_used: 100,
        unit_type: 'currency',
        currency: 'USD',
        health: 'critical',
      },
      secondary_limits: [],
    };
    const error: FleetEntry = {
      provider_id: 'error',
      account_id: 'default',
      critical_gauge: {
        service_name: 'Pay as you go',
        remaining: '$0.00',
        unit_type: 'currency',
        currency: 'USD',
        health: 'critical',
        error_type: 'api_error',
      },
      secondary_limits: [],
    };

    expect(buildRiskItems([cappedSpend, error], []).map((item) => item.level)).toEqual([
      'critical',
      'critical',
    ]);
  });

  it('keeps a forecast risk signal for a zero-balance spend card', () => {
    const zeroBalance: FleetEntry = {
      provider_id: 'payg',
      account_id: 'default',
      critical_gauge: {
        service_name: 'Pay as you go',
        remaining: '$0.00',
        unit_type: 'currency',
        currency: 'USD',
        health: 'critical',
      },
      secondary_limits: [],
    };

    const item = buildRiskItems([zeroBalance], [forecast('payg', 'risk', 120)])[0];
    expect(item.level).toBe('critical');
    expect(item.lead.forecast?.status).toBe('risk');
  });
});

describe('providerStatus', () => {
  it('reports the worse of the lead window and its forecast', () => {
    const hotSecondary: FleetEntry = {
      provider_id: 'claude',
      account_id: 'default',
      critical_gauge: { service_name: 'claude', pct_used: 20 },
      secondary_limits: [{ service_name: 'claude', pct_used: 90, window_type: 'weekly' }],
    };
    expect(providerStatus(buildRiskItems([hotSecondary], [])[0])).toBe('critical');
    // 40% used is fine, running out before the reset is not.
    expect(providerStatus(buildRiskItems([entry('a', 40)], [forecast('a', 'risk')])[0])).toBe(
      'critical',
    );
    expect(providerStatus(buildRiskItems([entry('a', 40)], [])[0])).toBe('ok');
  });

  it('reports ok for a spend card that has real data', () => {
    // A spend card has no percentage, so its status is "unknown"; the grid
    // shows "ok" when there is real data behind it.
    const spend: FleetEntry = {
      provider_id: 'anthropic',
      account_id: 'default',
      critical_gauge: {
        service_name: 'anthropic',
        used_value: 12.5,
        limit_value: 100,
      },
      secondary_limits: [],
    };
    const items = buildRiskItems([spend], []);
    expect(providerStatus(items[0])).toBe('ok');
  });
});

describe('byUrgency', () => {
  it('sorts most urgent first', () => {
    const items = buildRiskItems(
      [entry('low', 75), entry('high', 96), entry('calm', 5)],
      [],
    );
    expect(byUrgency(items).map((i) => i.entry.provider_id)).toEqual(['high', 'low', 'calm']);
  });

  it('puts a window that runs out before one that is only fuller', () => {
    const items = buildRiskItems([entry('full', 74), entry('fast', 52)], [forecast('fast', 'risk')]);
    expect(byUrgency(items).map((i) => i.entry.provider_id)).toEqual(['fast', 'full']);
  });

  it('puts the one that runs out sooner first, and a used-up one before both', () => {
    const runsOut = (id: string, at: string, window_type?: string): ForecastEntry => ({
      ...forecast(id, 'risk', 100, window_type),
      projected_limit_hit_at: at,
    });
    const items = buildRiskItems(
      [entry('unknown', 60), entry('later', 80), entry('sooner', 40), entry('gone', 100)],
      [
        forecast('unknown', 'risk'),
        runsOut('later', '2026-10-19T17:00:00Z'),
        runsOut('sooner', '2026-10-15T16:00:00Z'),
      ],
    );
    expect(byUrgency(items).map((i) => i.entry.provider_id)).toEqual([
      'gone',
      'sooner',
      'later',
      'unknown',
    ]);

    // The same inside one account: the weekly window runs out before the monthly.
    const [account] = buildRiskItems(
      [multiWindowEntry('oc')],
      [
        runsOut('oc', '2026-10-19T17:00:00Z', 'monthly'),
        runsOut('oc', '2026-10-17T07:00:00Z', 'weekly'),
      ],
    );
    expect(account.windows.map((w) => w.card.window_type)).toEqual([
      'weekly',
      'monthly',
      'session',
    ]);
  });

  it('keeps the incoming order for equal items', () => {
    const items = buildRiskItems([entry('b', 10), entry('a', 10)], []);
    expect(byUrgency(items).map((i) => i.entry.provider_id)).toEqual(['b', 'a']);
  });

  it('ranks as calm: scrubbed residual critical 0% cards (flags + detail prefix)', () => {
    // Pre-#293 Ollama residual after the startup scrub stamped the flags.
    const residual: FleetEntry = {
      provider_id: 'ollama',
      account_id: 'default',
      critical_gauge: {
        service_name: 'Ollama',
        pct_used: 0,
        health: 'critical',
        stale: true,
        collection_failing: true,
        detail: '⚠ Collection failing — timeout [Cached 346.1m ago]',
      },
      secondary_limits: [],
    };
    const items = buildRiskItems([residual, entry('hot', 96)], []);
    expect(items[0].level).toBe('ok');
    expect(byUrgency(items).map((i) => i.entry.provider_id)).toEqual(['hot', 'ollama']);
  });

  it('ranks as calm: residual critical 0% cards carrying collection_failing without detail prefix', () => {
    // Flag-only residual: collection_failing=true, no stale flag, no prefix.
    const residual: FleetEntry = {
      provider_id: 'ollama',
      account_id: 'default',
      critical_gauge: {
        service_name: 'Ollama',
        pct_used: 0,
        health: 'critical',
        collection_failing: true,
      },
      secondary_limits: [],
    };
    const items = buildRiskItems([residual, entry('hot', 96)], []);
    expect(items[0].level).toBe('ok');
    expect(byUrgency(items).map((i) => i.entry.provider_id)).toEqual(['hot', 'ollama']);
  });

  it('ranks as calm: residual used/limit-only critical cards (derivable pct, no pct_used)', () => {
    // Residual pre-#293 baked critical at 20% used/limit with no pct_used:
    // cardPct derives 20 → not critical → must not be urgent (the scrub
    // cannot rewrite health without explicit pct_used, so the frontend
    // gate is the only thing that can demote it).
    const residual: FleetEntry = {
      provider_id: 'ollama',
      account_id: 'default',
      critical_gauge: {
        service_name: 'Ollama',
        health: 'critical',
        used_value: 20,
        limit_value: 100,
        stale: true,
      },
      secondary_limits: [],
    };
    const items = buildRiskItems([residual, entry('hot', 96)], []);
    expect(items[0].level).toBe('ok');
    expect(byUrgency(items).map((i) => i.entry.provider_id)).toEqual(['hot', 'ollama']);
  });
});

describe('applyLayoutOrder', () => {
  it('orders by saved layout and appends unknown keys', () => {
    const items = buildRiskItems([entry('a', 1), entry('b', 2), entry('c', 3)], []);
    const ordered = applyLayoutOrder(items, ['b:default', 'a:default']);
    expect(ordered.map((i) => i.entry.provider_id)).toEqual(['b', 'a', 'c']);
  });

  it('falls back to the provider order when there is no account order', () => {
    const items = buildRiskItems([entry('a', 1), entry('b', 2), entry('c', 3)], []);
    const ids = (account: string[], provider: string[]) =>
      applyLayoutOrder(items, account, provider).map((i) => i.entry.provider_id);
    expect(ids([], ['c', 'a'])).toEqual(['c', 'a', 'b']);
    expect(ids(['b:default'], ['c', 'a'])).toEqual(['b', 'a', 'c']);
  });

  it('places a Claude Console account with the Claude family', () => {
    const items = buildRiskItems([entry('a', 1), entry('anthropic_console', 2)], []);
    const ordered = applyLayoutOrder(items, [], ['anthropic', 'a']);
    expect(ordered.map((i) => i.entry.provider_id)).toEqual(['anthropic_console', 'a']);
  });

  it('ranks a family by its first entry in the provider order', () => {
    const items = buildRiskItems([entry('a', 1), entry('anthropic', 2)], []);
    const ordered = applyLayoutOrder(items, [], ['anthropic_console', 'a', 'anthropic']);
    expect(ordered.map((i) => i.entry.provider_id)).toEqual(['anthropic', 'a']);
  });
});

describe('mergeVisibleOrder', () => {
  it('moves the visible keys and keeps the others in place', () => {
    expect(mergeVisibleOrder(['a', 'gone', 'b', 'c'], ['c', 'a', 'b'])).toEqual([
      'c',
      'gone',
      'a',
      'b',
    ]);
  });
});

describe('used-up accounts', () => {
  const inHours = (h: number) => new Date(Date.UTC(2026, 9, 15, 10) + h * 3_600_000).toISOString();
  const quota = (window_type: string, pct_used: number, o: Partial<LimitCard> = {}): LimitCard => ({
    service_name: 'svc',
    window_type,
    pct_used,
    reset_at: inHours(1),
    ...o,
  });
  const usedUp = (cards: LimitCard[], provider = 'p') =>
    buildRiskItems(
      [
        {
          provider_id: provider,
          account_id: 'default',
          critical_gauge: cards[0],
          secondary_limits: cards.slice(1),
        },
      ],
      [],
    )[0].usedUp;

  it('is blocked by one account-wide window (OpenCode monthly)', () => {
    const state = usedUp([
      quota('monthly', 100, { reset_at: inHours(264) }),
      quota('weekly', 51),
      quota('session', 0),
    ]);
    expect(state?.card.window_type).toBe('monthly');
    expect(state?.returnAt).toBe(inHours(264));
  });

  it('is blocked when the only scope is used up (ChatGPT session)', () => {
    const codex = { variant: 'Codex' };
    expect(usedUp([quota('session', 100, codex), quota('weekly', 31, codex)])).not.toBeNull();
  });

  it('is usable while another pool has room (Antigravity)', () => {
    expect(
      usedUp([
        quota('weekly', 100, { variant: 'frontier' }),
        quota('weekly', 24, { variant: 'gemini' }),
      ]),
    ).toBeNull();
  });

  it('is usable when only one model is used up (Claude Sonnet)', () => {
    expect(usedUp([quota('weekly', 100, { model_id: 'sonnet' }), quota('weekly', 60)])).toBeNull();
  });

  it('waits for the latest reset among several blocking windows', () => {
    const state = usedUp([
      quota('session', 100, { reset_at: inHours(1) }),
      quota('weekly', 100, { reset_at: inHours(29) }),
    ]);
    expect(state?.returnAt).toBe(inHours(29));
  });

  it('is back with the first pool when every pool is used up', () => {
    const state = usedUp([
      quota('weekly', 100, { variant: 'frontier', reset_at: inHours(60) }),
      quota('session', 100, { variant: 'gemini', reset_at: inHours(2) }),
      quota('weekly', 100, { variant: 'gemini', reset_at: inHours(40) }),
    ]);
    expect(state?.card.variant).toBe('gemini');
    expect(state?.returnAt).toBe(inHours(40));
  });

  it('picks the first pool back regardless of the order, and a known time over none', () => {
    const late = quota('weekly', 100, { variant: 'a', reset_at: inHours(60) });
    const soon = quota('weekly', 100, { variant: 'b', reset_at: inHours(2) });
    const unknown = quota('weekly', 100, { variant: 'c', reset_at: null });
    expect(usedUp([late, soon])?.returnAt).toBe(inHours(2));
    expect(usedUp([soon, late])?.returnAt).toBe(inHours(2));
    expect(usedUp([unknown, late])?.returnAt).toBe(inHours(60));
    expect(usedUp([late, unknown])?.returnAt).toBe(inHours(60));
  });

  it('treats the Kimi "total" pool as the whole account', () => {
    const cards = [quota('monthly', 100, { variant: 'total' }), quota('monthly', 5, { variant: 'code' })];
    expect(usedUp(cards, 'kimi_coding')).not.toBeNull();
    expect(usedUp(cards)).toBeNull();
  });

  it.each([
    ['stale', { stale: true }],
    ['failing', { collection_failing: true }],
    ['an error card', { error_type: 'auth' }],
    ['unlimited', { is_unlimited: true }],
    ['just below the limit', { pct_used: 99.8 }],
  ])('is never used up when the card is %s', (_, o) => {
    expect(usedUp([quota('weekly', 100, o)])).toBeNull();
  });

  it('is usable while an unlimited model remains', () => {
    expect(
      usedUp([
        quota('monthly', 100, { variant: 'Premium' }),
        { service_name: 'svc', is_unlimited: true, variant: 'Chat' },
      ]),
    ).toBeNull();
  });

  it('has no return time when the provider gives no reset', () => {
    expect(usedUp([quota('weekly', 100, { reset_at: null })])).toMatchObject({ returnAt: null });
    expect(
      usedUp([quota('weekly', 100, { reset_at: null }), quota('session', 100)])?.returnAt,
    ).toBeNull();
  });

  it('lists the soonest back first and an unknown time last', () => {
    const account = (id: string, reset_at: string | null): FleetEntry => ({
      provider_id: id,
      account_id: 'default',
      critical_gauge: quota('weekly', 100, { reset_at }),
      secondary_limits: [],
    });
    const items = buildRiskItems(
      [
        account('never', null),
        account('late', inHours(30)),
        account('nor-this', null),
        account('soon', inHours(1)),
        entry('ok', 10),
      ],
      [],
    );
    expect(usedUpItems(items).map((i) => i.entry.provider_id)).toEqual([
      'soon',
      'late',
      'never',
      'nor-this',
    ]);
  });
});
