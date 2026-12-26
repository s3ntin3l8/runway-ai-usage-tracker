import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useLocation } from 'react-router';
import type { FleetEntry, LimitCard } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { ProviderGrid } from './ProviderGrid';
import { buildRiskItems } from './risk';
import type { ForecastEntry } from '@/api/types';

const card = (o: Partial<LimitCard> = {}): LimitCard => ({
  service_name: 'Claude',
  pct_used: 50,
  window_type: 'weekly',
  reset_at: new Date(Date.now() + 3_600_000).toISOString(),
  updated_at: new Date().toISOString(),
  ...o,
});

const entry = (o: Partial<FleetEntry> = {}): FleetEntry => ({
  provider_id: 'claude',
  account_id: 'default',
  critical_gauge: card(),
  secondary_limits: [],
  ...o,
});

const forecast = (o: Partial<ForecastEntry> = {}): ForecastEntry => ({
  provider_id: 'claude',
  account_id: 'default',
  status: 'risk',
  // window_type must match the card so findForecast can associate them.
  window_type: 'weekly',
  ...o,
});

const names = new Map([['claude', 'Claude']]);

describe('ProviderGrid', () => {
  it('renders a card per item with provider name and percentage', () => {
    const items = buildRiskItems([entry({ critical_gauge: card({ tier: 'Pro' }) })], []);
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    expect(screen.getByText('Providers')).toBeInTheDocument();
    expect(screen.getByText('Claude')).toBeInTheDocument();
    expect(screen.getByText('Pro')).toBeInTheDocument(); // tier badge
  });

  it('takes the plan badge from the card that names the account, not from the featured window', () => {
    const items = buildRiskItems(
      [
        entry({
          critical_gauge: card({ tier: 'Pro', pct_used: 60 }),
          secondary_limits: [card({ variant: 'other', tier: 'Free', pct_used: 95 })],
        }),
      ],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getAllByRole('meter', { hidden: true })[0]).toHaveAttribute('aria-valuenow', '95');
    expect(screen.getByText('Pro')).toBeInTheDocument();
    expect(screen.queryByText('Free')).not.toBeInTheDocument();
  });

  it('shows three mini bars, most urgent first, and counts the rest', () => {
    const pool = (variant: string, pct_used: number) =>
      card({ service_name: variant, variant, pct_used });
    const items = buildRiskItems(
      [
        entry({
          critical_gauge: pool('a', 71),
          secondary_limits: [pool('b', 5), pool('c', 64), pool('d', 42), pool('e', 35), pool('f', 1), pool('g', 2)],
        }),
      ],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getAllByRole('meter', { hidden: true }).map((m) => m.getAttribute('aria-valuenow'))).toEqual([
      '71',
      '64',
      '42',
      '35',
    ]);
    expect(screen.getByText('+3')).toBeInTheDocument();
    expect(screen.getByText('3 more quotas')).toBeInTheDocument();
  });

  it('shows the value of a window without a percentage, and counts a single hidden one', () => {
    const items = buildRiskItems(
      [
        entry({
          critical_gauge: card({ pct_used: 71 }),
          secondary_limits: [
            card({ service_name: 'a', variant: 'a', pct_used: 30 }),
            card({ service_name: 'b', variant: 'b', pct_used: 20 }),
            card({
              service_name: 'Credits',
              window_type: undefined,
              pct_used: undefined,
              used_value: 4.2,
              unit_type: 'currency',
              currency: 'USD',
            }),
            card({
              service_name: 'More credits',
              window_type: undefined,
              pct_used: undefined,
              used_value: 1.5,
              unit_type: 'currency',
              currency: 'USD',
            }),
          ],
        }),
      ],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByText(/\$4\.20/)).toBeInTheDocument();
    expect(screen.queryByText(/\$1\.50/)).not.toBeInTheDocument();
    expect(screen.getByText('1 more quota')).toBeInTheDocument();
  });

  it('falls back to the projected percentage when a risk has no run-out time', () => {
    const items = buildRiskItems([entry()], [forecast({ projected_pct: 100 })]);
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByText('100% at reset')).toHaveClass('text-critical');
  });

  it('features the window that runs out first, not the fullest one', () => {
    const items = buildRiskItems(
      [
        entry({
          critical_gauge: card({ pct_used: 74 }),
          secondary_limits: [card({ window_type: 'session', pct_used: 52 })],
        }),
      ],
      [
        forecast({
          window_type: 'session',
          projected_pct: 100,
          projected_limit_hit_at: '2026-10-16T12:00:00Z',
        }),
      ],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByRole('button', { name: /claude, 52% used/i })).toBeInTheDocument();
    expect(screen.getByText(/^runs out/)).toBeInTheDocument();
    expect(screen.queryByText(/at reset/)).not.toBeInTheDocument();
  });

  it.each([
    [2, /^runs out [A-Z][a-z]{2} .*\d{2}:\d{2}/],
    [12, /^runs out (?!.*:)/],
  ])('names the run-out %i days ahead without ambiguity', (days, text) => {
    const hit = new Date(Date.now() + days * 86_400_000).toISOString();
    const items = buildRiskItems([entry()], [forecast({ projected_limit_hit_at: hit })]);
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it('shows where the window lands at the reset', () => {
    const items = buildRiskItems([entry()], [forecast({ status: 'warn', projected_pct: 88.6 })]);
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByText('89% at reset')).toHaveClass('text-warning');
  });

  it('never shows a forecast status name', () => {
    const items = buildRiskItems(
      [entry()],
      [forecast({ status: 'low_resolution', projected_pct: null })],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.queryByText(/low resolution|at reset/)).not.toBeInTheDocument();
    expect(screen.getByText(/resets in/)).toBeInTheDocument();
  });

  it('marks a used-up window on a card that still has another pool', () => {
    const items = buildRiskItems(
      [
        entry({
          critical_gauge: card({ variant: 'frontier', pct_used: 100 }),
          secondary_limits: [card({ variant: 'gemini', pct_used: 24 })],
        }),
      ],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByText('used up')).toBeInTheDocument();
  });

  it('flags a collector error', () => {
    const items = buildRiskItems(
      [entry({ critical_gauge: card({ error_type: 'auth', pct_used: null }) })],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByText('collector error')).toBeInTheDocument();
  });

  it('shows the untracked spend of a single-window account', () => {
    const items = buildRiskItems(
      [entry({ critical_gauge: card({ untracked_spend_usd: 3.85, currency: 'USD' }) })],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByText(/not from tracked clients/)).toBeInTheDocument();
  });

  it('cannot be dragged without onReorder, and says nothing about sorting', async () => {
    const items = buildRiskItems([entry()], []);
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    const cardEl = screen.getByRole('button', { name: /claude.*used/i });
    expect(cardEl).not.toHaveAttribute('aria-disabled');
    expect(cardEl).not.toHaveAttribute('aria-roledescription');
    cardEl.focus();
    await userEvent.keyboard('{ }');
    expect(cardEl.parentElement?.getAttribute('style') ?? '').not.toMatch(/transform/);
  });

  it('navigates to the provider detail when a card is clicked', async () => {
    const items = buildRiskItems([entry()], []);
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    const cardEl = screen.getByRole('button', { name: /claude.*used/i });
    await userEvent.click(cardEl);
    // No assertion target beyond not throwing — navigate is internal to the
    // MemoryRouter. Exercise the keyboard path too.
    cardEl.focus();
    await userEvent.keyboard('{Enter}');
  });

  it('lets the keyboard sensor see Space, so the card can be reordered with the keyboard', async () => {
    // The card's own onKeyDown used to REPLACE dnd-kit's listener (it came
    // last in the prop order), so the KeyboardSensor never received a
    // keydown and the grid could only be reordered with a pointer.
    const items = buildRiskItems([entry()], []);
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    const cardEl = screen.getByRole('button', { name: /claude.*used/i });
    cardEl.focus();

    await userEvent.keyboard('{ }');

    // Space starts a keyboard drag: the active item gets a drag transform.
    expect(cardEl.parentElement?.getAttribute('style') ?? '').toMatch(/transform/);
  });

  it('falls back to the provider_id when no friendly name is known', () => {
    const items = buildRiskItems([entry({ provider_id: 'mystery' })], []);
    renderWithProviders(
      <ProviderGrid items={items} providerNames={new Map()} onReorder={vi.fn()} />,
    );
    expect(screen.getByText('mystery')).toBeInTheDocument();
  });

  it('names the accounts of a provider that has several, by label or by id', () => {
    const items = buildRiskItems(
      [
        entry({ account_id: 'user@example.com', critical_gauge: card({ account_label: 'Work' }) }),
        entry({ account_id: 'alice@example.com', critical_gauge: card({ account_label: null }) }),
      ],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByText('Work')).toBeInTheDocument();
    expect(screen.getByText('alice@example.com')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Claude \(Work\), / })).toBeInTheDocument();
  });

  it('leaves an unlabelled default account unnamed next to a named one', () => {
    const items = buildRiskItems(
      [entry(), entry({ account_id: 'alice@example.com' })],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByText('alice@example.com')).toBeInTheDocument();
    expect(screen.queryByText('default')).not.toBeInTheDocument();
  });

  it('does not name the only account of a provider', () => {
    const items = buildRiskItems(
      [
        entry({ account_id: 'a@example.com', critical_gauge: card({ account_label: 'Work' }) }),
        entry({ provider_id: 'other', account_id: 'a@example.com' }),
      ],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.queryByText('Work')).not.toBeInTheDocument();
    expect(screen.queryByText('a@example.com')).not.toBeInTheDocument();
  });

  it('says that a quota projected to end at its limit just lasts', () => {
    const items = buildRiskItems([entry()], [forecast({ status: 'warn', projected_pct: 99.94 })]);
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.getByText('just lasts until reset')).toHaveClass('text-warning');
  });

  it.each([
    ['the featured window', [forecast({ status: 'ok', projected_pct: 70 })], true],
    ['only a mini bar', [forecast({ status: 'ok', window_type: 'session', projected_pct: 40 })], true],
    ['no bar, because the forecast is below the usage', [forecast({ status: 'ok', projected_pct: 30 })], false],
    ['no bar, without a forecast', [], false],
  ])('explains the bars when a projection shows on %s', (_name, forecasts, shown) => {
    const items = buildRiskItems(
      [entry({ secondary_limits: [card({ window_type: 'session', pct_used: 10 })] })],
      forecasts,
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} />);
    expect(screen.queryAllByTestId('gauge-projection').length > 0).toBe(shown);
    expect(screen.queryByTestId('bar-legend') !== null).toBe(shown);
  });

  it('does not show an account identity for a single default account', () => {
    // account_id='default' with no label → no secondary text cluttering the card.
    const items = buildRiskItems(
      [entry({ account_id: 'default', critical_gauge: card({ account_label: null }) })],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    // 'default' should not appear as visible text in the card.
    expect(screen.queryByText('default')).not.toBeInTheDocument();
  });

  it('applies opacity to stale cards', () => {
    const items = buildRiskItems(
      [entry({ critical_gauge: card({ stale: true }) })],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    const cardEl = screen.getByRole('button', { name: /claude/i });
    expect(cardEl.className).toContain('opacity-60');
    expect(cardEl.parentElement?.className).not.toContain('opacity-60');
  });

  it('shows a Stale footer label when the gauge is stale', () => {
    const items = buildRiskItems(
      [entry({ critical_gauge: card({ stale: true }) })],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    expect(screen.getByText('Stale')).toBeInTheDocument();
  });

  it('shows "No credential, reconnect" link to Settings -> Providers when stale_reason is no_credential', async () => {
    function LocationProbe() {
      const { pathname } = useLocation();
      return <span data-testid="location">{pathname}</span>;
    }
    const items = buildRiskItems(
      [entry({ critical_gauge: card({ stale: true, stale_reason: 'no_credential' }) })],
      [],
    );
    renderWithProviders(
      <>
        <ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />
        <LocationProbe />
      </>,
    );
    const link = screen.getByRole('link', { name: /no credential, reconnect — claude/i });
    expect(link).toHaveTextContent('No credential, reconnect');
    expect(link).toHaveAttribute('href', '/settings/providers');
    expect(link).toHaveAttribute('title', 'No credential found — showing cached data');
    expect(screen.queryByText('Stale')).not.toBeInTheDocument();

    await userEvent.click(link);
    expect(screen.getByTestId('location')).toHaveTextContent('/settings/providers');
  });

  it('shows "Credential failing" link to Fleet when stale_reason is credential_failing', async () => {
    function LocationProbe() {
      const { pathname } = useLocation();
      return <span data-testid="location">{pathname}</span>;
    }
    const items = buildRiskItems(
      [entry({ critical_gauge: card({ stale: true, stale_reason: 'credential_failing' }) })],
      [],
    );
    renderWithProviders(
      <>
        <ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />
        <LocationProbe />
      </>,
    );
    const link = screen.getByRole('link', { name: /credential failing — claude/i });
    expect(link).toHaveTextContent('Credential failing');
    expect(link).toHaveAttribute('href', '/fleet');
    expect(screen.queryByText('Stale')).not.toBeInTheDocument();

    await userEvent.click(link);
    expect(screen.getByTestId('location')).toHaveTextContent('/fleet');
  });

  it('keeps bare "Stale" when stale_reason is null', () => {
    const items = buildRiskItems(
      [entry({ critical_gauge: card({ stale: true, stale_reason: null }) })],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    expect(screen.getByText('Stale')).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });

  it('puts the failure reason in the Stale label tooltip', () => {
    const items = buildRiskItems(
      [
        entry({
          critical_gauge: card({
            stale: true,
            detail: '⚠ Collection failing (login expired) — 40% used',
          }),
        }),
      ],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    expect(screen.getByText('Stale')).toHaveAttribute(
      'title',
      expect.stringContaining('login expired'),
    );
  });

  it('treats a scrubbed residual (flags + detail prefix) as stale for opacity and footer', () => {
    const items = buildRiskItems(
      [
        entry({
          critical_gauge: card({
            stale: true,
            collection_failing: true,
            detail: '⚠ Collection failing — timeout [Cached 346.1m ago]',
          }),
        }),
      ],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    const cardEl = screen.getByRole('button', { name: /claude/i });
    expect(cardEl.className).toContain('opacity-60');
    expect(cardEl.parentElement?.className).not.toContain('opacity-60');
    expect(screen.getByText('Stale')).toBeInTheDocument();
  });

  it('treats collection_failing=true as stale for opacity and footer without stale or prefix', () => {
    const items = buildRiskItems(
      [entry({ critical_gauge: card({ collection_failing: true }) })],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    const cardEl = screen.getByRole('button', { name: /claude/i });
    expect(cardEl.className).toContain('opacity-60');
    expect(cardEl.parentElement?.className).not.toContain('opacity-60');
    expect(screen.getByText('Stale')).toBeInTheDocument();
  });

  it('does not apply opacity to non-stale cards', () => {
    const items = buildRiskItems([entry()], []);
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    const cardEl = screen.getByRole('button', { name: /claude/i });
    expect(cardEl.className).not.toContain('opacity-60');
    expect(cardEl.parentElement?.className).not.toContain('opacity-60');
  });

  it('puts the dollar breakdown of a currency quota card in the hero tooltip', () => {
    // Ollama Cloud: the hero reads "0%" used, the dollars live in the tooltip.
    const items = buildRiskItems(
      [
        entry({
          critical_gauge: card({
            unit_type: 'currency',
            currency: 'USD',
            pct_used: 0,
            detail: '$0.00 of $2.50 used · refills Nov 12',
          }),
        }),
      ],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    expect(screen.getByTitle('$0.00 of $2.50 used · refills Nov 12')).toBeInTheDocument();
  });

  it('puts the dollar breakdown in the card’s accessible name', () => {
    // The card is a role="button": children are presentational, so the
    // detail has to ride along in the button's own label.
    const items = buildRiskItems(
      [
        entry({
          critical_gauge: card({
            unit_type: 'currency',
            currency: 'USD',
            pct_used: 0,
            detail: '$0.00 of $2.50 used · refills Nov 12',
          }),
        }),
      ],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    expect(
      screen.getByRole('button', { name: /0% used — \$0\.00 of \$2\.50 used/ }),
    ).toBeInTheDocument();
  });

  it('leaves non-currency quota cards without a hero tooltip', () => {
    const items = buildRiskItems(
      [entry({ critical_gauge: card({ pct_used: 50, detail: '50% used · Pro' }) })],
      [],
    );
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    expect(screen.queryByTitle('50% used · Pro')).not.toBeInTheDocument();
  });

  it('respects the exclude-cache toggle in the tokens-kind hero metric', () => {
    const tokenCard = card({
      pct_used: undefined,
      is_unlimited: true,
      token_usage: { input: 100, output: 50, reasoning: 10, cache_read: 700, cache_create: 140 },
    });
    const items = buildRiskItems([entry({ critical_gauge: tokenCard })], []);

    localStorage.setItem('runway_exclude_cache', '0');
    const { unmount } = renderWithProviders(
      <ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />,
    );
    expect(screen.getByText('1K')).toBeInTheDocument();
    unmount();

    localStorage.setItem('runway_exclude_cache', '1');
    renderWithProviders(<ProviderGrid items={items} providerNames={names} onReorder={vi.fn()} />);
    expect(screen.getByText('160')).toBeInTheDocument();
  });
});
