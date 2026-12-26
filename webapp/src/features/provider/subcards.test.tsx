// Sub-card components: ProviderKpis, ProviderErrorBanner, ProviderTrendCard,
// RecentSessions.
import { screen, waitFor } from '@testing-library/react';
import { renderWithProviders } from '@/test/utils';
import { ProviderKpis } from './ProviderKpis';
import { ProviderErrorBanner } from './ProviderErrorBanner';
import { ProviderAnomalies } from './ProviderAnomalies';
import { ProviderTrendCard } from './ProviderTrendCard';
import { RecentSessions } from './RecentSessions';
import { resolveScope } from './period';
import * as api from '@/api/endpoints';
import {
  anomaliesResponse,
  costForecast,
  cumulativeResponse,
  currentPeriod,
  errorEvents,
  emptyEvents,
  fleetEntry,
  forecastEntry,
  limitCard,
  forecastResponse,
  historyChart,
  pastPeriod,
  rollingScope,
  session,
} from './test-fixtures';

vi.mock('@/api/endpoints');
vi.mock('@/features/history/HistoryChart', () => ({
  HistoryChart: () => <div data-testid="history-chart" />,
}));

// Live-month scope: KPI tiles show the MTD/EOM projection labels.
const scope = currentPeriod();

const tile = (label: string) => screen.getByText(label).parentElement;

describe('ProviderKpis', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchForecast).mockResolvedValue(forecastResponse([forecastEntry()]));
    vi.mocked(api.fetchCostForecast).mockResolvedValue(costForecast());
    vi.mocked(api.fetchCumulative).mockResolvedValue(cumulativeResponse());
  });

  it('renders the six KPI tiles with values', async () => {
    renderWithProviders(
      <ProviderKpis entry={fleetEntry({ billing_type: 'subscription' })} scope={scope} />,
    );
    expect(await screen.findByText('Current')).toBeInTheDocument();
    expect(screen.getByText('Projected at reset')).toBeInTheDocument();
    expect(screen.getByText('Estimated cost (MTD)')).toBeInTheDocument();
    expect(screen.getByText('Estimated cost per day (7d)')).toBeInTheDocument();
    expect(screen.getByText(`Tokens · ${scope.label}`)).toBeInTheDocument();
    expect(screen.getByText(`Cache hit · ${scope.label}`)).toBeInTheDocument();
  });

  it('labels pay-as-you-go account values as reported cost', async () => {
    renderWithProviders(<ProviderKpis entry={fleetEntry({ billing_type: 'pay_as_you_go' })} scope={scope} />);
    expect(await screen.findByText('Cost (MTD)')).toBeInTheDocument();
    expect(screen.getByText('Cost per day (7d)')).toBeInTheDocument();
  });

  it('labels unknown account values neutrally', async () => {
    renderWithProviders(<ProviderKpis entry={fleetEntry({ billing_type: 'unknown' })} scope={scope} />);
    expect(await screen.findByText('Cost (MTD)')).toBeInTheDocument();
  });

  it('falls back to recorded range spend outside the live month', async () => {
    const past = resolveScope({ days: 30 });
    renderWithProviders(
      <ProviderKpis entry={fleetEntry({ billing_type: 'subscription' })} scope={past} />,
    );
    expect(await screen.findByText(`Estimated cost · ${past.label}`)).toBeInTheDocument();
    // Nothing to compare with, so the month stands alone.
    await waitFor(() =>
      expect(tile('Estimated cost this month')).toHaveTextContent(/this month\$12\.50$/),
    );
  });

  const range = ['Estimated cost this month', '↑ up 25%vs 1–14 Sep'] as const;
  const live = ['Estimated cost (MTD)', '↑ up 25%vs 1–14 Sep · → $37.50 EOM'] as const;
  const spend = { pct_used: null, unit_type: 'currency', remaining: '$5.00' };
  const tokens = { pct_used: null, unit_type: 'tokens' };
  it.each([
    ['a range', resolveScope({ days: 7 }), {}, ...range],
    ['the live month', currentPeriod(), {}, ...live],
    ['a range of spend', resolveScope({ days: 7 }), spend, ...range],
    ['the live month of spend', currentPeriod(), spend, ...live],
    ['a range of tokens', resolveScope({ days: 7 }), tokens, ...range],
    ['the live month of tokens', currentPeriod(), tokens, ...live],
  ])('compares this month with last month for %s', async (_name, selected, card, label, text) => {
    vi.mocked(api.fetchCostForecast).mockResolvedValue(
      costForecast({
        previous_month: {
          month: '2026-09',
          total: 30,
          compared_days: 14,
          cost: 10,
          previous_cost: 8,
          tokens: 1,
          previous_tokens: 1,
        },
      }),
    );
    renderWithProviders(
      <ProviderKpis
        entry={fleetEntry({ billing_type: 'subscription', critical_gauge: limitCard(card) })}
        scope={selected}
      />,
    );
    await waitFor(() => expect(tile(label)).toHaveTextContent(`$12.50${text}`));
  });

  it('names the window of the projection', async () => {
    renderWithProviders(<ProviderKpis entry={fleetEntry()} scope={scope} />);
    await waitFor(() =>
      expect(tile('Projected at reset')).toHaveTextContent('70%Weekly · 80% conf'),
    );
  });

  it('falls back to the raw window name', async () => {
    const card = limitCard({ window_type: 'unknown', pct_used: 40 });
    renderWithProviders(
      <ProviderKpis entry={fleetEntry({ critical_gauge: card })} scope={scope} />,
    );
    await waitFor(() => expect(tile('Projected at reset')).toHaveTextContent(/unknown/));
  });

  // Pins the three-way enable gates in ProviderKpis.tsx: per scope exactly one
  // of the month / range query paths may fetch, alongside the always-on live
  // lifetime bucket. Flipping any `enabled` flag fails these.
  describe('cumulative query gating', () => {
    it('requests only the live bucket for the live-month scope', async () => {
      renderWithProviders(
        <ProviderKpis entry={fleetEntry({ billing_type: 'subscription' })} scope={currentPeriod()} />,
      );
      expect(await screen.findByText('Current')).toBeInTheDocument();
      expect(api.fetchCumulative).toHaveBeenCalledWith({
        provider_id: 'anthropic',
        account_id: 'me@example.com',
      });
      expect(api.fetchCumulative).not.toHaveBeenCalledWith(
        expect.objectContaining({ period_type: expect.anything() }),
      );
      expect(api.fetchCumulative).not.toHaveBeenCalledWith(
        expect.objectContaining({ since: expect.anything() }),
      );
    });

    it('requests only the month bucket for a past-month scope', async () => {
      renderWithProviders(
        <ProviderKpis
          entry={fleetEntry({ billing_type: 'subscription' })}
          scope={pastPeriod('2026-01')}
        />,
      );
      expect(await screen.findByText('Current')).toBeInTheDocument();
      expect(api.fetchCumulative).toHaveBeenCalledWith(
        expect.objectContaining({ period_type: 'month', period_key: '2026-01' }),
      );
      expect(api.fetchCumulative).not.toHaveBeenCalledWith(
        expect.objectContaining({ since: expect.anything() }),
      );
    });

    it('requests only the range bucket for a rolling scope', async () => {
      renderWithProviders(
        <ProviderKpis entry={fleetEntry({ billing_type: 'subscription' })} scope={rollingScope(30)} />,
      );
      expect(await screen.findByText('Current')).toBeInTheDocument();
      expect(api.fetchCumulative).toHaveBeenCalledWith(
        expect.objectContaining({ since: expect.any(String), until: expect.any(String) }),
      );
      expect(api.fetchCumulative).not.toHaveBeenCalledWith(
        expect.objectContaining({ period_type: expect.anything() }),
      );
    });
  });

  describe('tokens kind (unlimited / passive provider)', () => {
    const tokenFleetEntry = () =>
      fleetEntry({
        provider_id: 'opencode-free',
        critical_gauge: {
          service_name: 'Opencode Free',
          provider_id: 'opencode-free',
          account_id: 'me@example.com',
          is_unlimited: true,
          window_type: 'lifetime',
          token_usage: {
            input: 45_000_000,
            output: 600_000,
            reasoning: 38_000,
            cache_read: 700_000_000,
            cache_create: 43_000_000,
            total: 45_638_000,
          },
          msgs: 1000,
        },
      });

    it.each([
      { excludeCache: false, expected: '788.64M' },
      { excludeCache: true, expected: '45.64M' },
    ])('shows selected-month tokens with excludeCache=$excludeCache', async ({
      excludeCache,
      expected,
    }) => {
      const monthKey = new Date().toISOString().slice(0, 7);
      const response = cumulativeResponse({ current_month_key: monthKey });
      response.cumulative[0].provider_id = 'opencode-free';
      response.cumulative[0][monthKey] = {
        tokens_input: 45_000_000,
        tokens_output: 600_000,
        tokens_reasoning: 38_000,
        tokens_cache_read: 700_000_000,
        tokens_cache_create: 43_000_000,
      };
      vi.mocked(api.fetchCumulative).mockResolvedValue(response);
      renderWithProviders(
        <ProviderKpis entry={tokenFleetEntry()} scope={scope} excludeCache={excludeCache} />,
      );
      expect(await screen.findByText(expected)).toBeInTheDocument();
    });

    it('shows an em dash when the selected bucket has no data', async () => {
      const response = cumulativeResponse();
      response.cumulative = [];
      vi.mocked(api.fetchCumulative).mockResolvedValue(response);
      renderWithProviders(<ProviderKpis entry={tokenFleetEntry()} scope={scope} />);

      await waitFor(() => {
        const messagesTile = screen.getByText('Messages').parentElement;
        expect(messagesTile).toHaveTextContent('—');
      });
    });
  });
});

describe('ProviderErrorBanner', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchAnomalies).mockResolvedValue(anomaliesResponse());
    vi.mocked(api.fetchEvents).mockResolvedValue(emptyEvents());
  });

  it('renders nothing when there are no spikes or errors', async () => {
    const { container } = renderWithProviders(
      <ProviderErrorBanner providerId="anthropic" accountId="me@example.com" />,
    );
    // Wait a tick for queries to settle; nothing renders.
    await Promise.resolve();
    expect(container.querySelector('[class*="critical"]')).toBeNull();
  });

  it('surfaces a recent-errors banner', async () => {
    vi.mocked(api.fetchEvents).mockResolvedValue(errorEvents());
    renderWithProviders(<ProviderErrorBanner providerId="anthropic" accountId="me@example.com" />);
    expect(await screen.findByText(/error in the last 24h/i)).toBeInTheDocument();
    expect(screen.getByText(/overloaded/i)).toBeInTheDocument();
  });

});

describe('ProviderAnomalies', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchAnomalies).mockResolvedValue(anomaliesResponse());
  });

  it('shows the today-versus-history comparison in its own card', async () => {
    vi.mocked(api.fetchAnomalies).mockResolvedValue(
      anomaliesResponse({
        anomalies: [
          {
            provider_id: 'anthropic',
            account_id: 'me@example.com',
            model_id: 'claude-opus',
            today_tokens: 50000,
            today_cost_usd: 5,
            historical_mean_tokens: 1000,
            historical_stddev_tokens: 200,
            z_score_tokens: 4.2,
            verdict: 'spike',
          },
        ],
      }),
    );
    renderWithProviders(<ProviderAnomalies providerId="anthropic" accountId="me@example.com" />);
    expect(await screen.findByText('Usage anomalies')).toBeInTheDocument();
    expect(await screen.findByText(/today vs prior 30 days/i)).toBeInTheDocument();
    expect(await screen.findByText('claude-opus')).toBeInTheDocument();
  });

  it('stays away when there is nothing to report', async () => {
    const { container } = renderWithProviders(
      <ProviderAnomalies providerId="anthropic" accountId="me@example.com" />,
    );
    await waitFor(() => expect(api.fetchAnomalies).toHaveBeenCalled());
    await Promise.resolve();
    expect(container).toBeEmptyDOMElement();
  });

  it('explains when the selected source is no longer registered', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [] });
    renderWithProviders(
      <ProviderAnomalies providerId="anthropic" accountId="me@example.com" />,
      { route: '/provider/anthropic?sidecar=removed-host' },
    );
    expect(
      await screen.findByText(/selected source is no longer registered/i),
    ).toBeInTheDocument();
  });
});

describe('ProviderTrendCard', () => {
  beforeEach(() => vi.clearAllMocks());

  it('renders the chart when bars exist', async () => {
    vi.mocked(api.fetchHistoryChart).mockResolvedValue(historyChart(true));
    renderWithProviders(
      <ProviderTrendCard
        providerId="anthropic"
        accountId="me@example.com"
        metric="tokens"
        title="Tokens per day"
      />,
    );
    expect(await screen.findByTestId('history-chart')).toBeInTheDocument();
    expect(screen.getByText('Tokens per day')).toBeInTheDocument();
  });

  it('shows the no-data message for the default range', async () => {
    vi.mocked(api.fetchHistoryChart).mockResolvedValue(historyChart(false));
    renderWithProviders(
      <ProviderTrendCard
        providerId="anthropic"
        accountId="me@example.com"
        metric="cost"
        title="Cost per day"
      />,
    );
    expect(await screen.findByText(/no data in this range/i)).toBeInTheDocument();
    // Default fallback range (last 7 days) drives the initial fetch.
    expect(api.fetchHistoryChart).toHaveBeenCalledWith(expect.objectContaining({ days: 7 }));
  });
});

describe('RecentSessions', () => {
  beforeEach(() => vi.clearAllMocks());

  it('renders cards for recent sessions', async () => {
    vi.mocked(api.fetchSessions).mockResolvedValue({
      sessions: [session({ session_id: 'feedface0000' })],
    });
    renderWithProviders(<RecentSessions providerId="anthropic" accountId="me@example.com" />);
    expect(await screen.findByText('feedface')).toBeInTheDocument();
    expect(screen.getByText('Recent sessions')).toBeInTheDocument();
  });

  it('shows the session name with the short id as a suffix', async () => {
    vi.mocked(api.fetchSessions).mockResolvedValue({
      sessions: [session({ session_id: 'feedface0000', name: 'Fix the Login bug' })],
    });
    renderWithProviders(<RecentSessions providerId="anthropic" accountId="me@example.com" />);
    expect(await screen.findByText('Fix the Login bug')).toBeInTheDocument();
    expect(screen.getByText('feedface')).toBeInTheDocument();
    expect(screen.getByTitle('Fix the Login bug (feedface0000)')).toBeInTheDocument();
  });

  it('renders only the short id when the session has no name', async () => {
    vi.mocked(api.fetchSessions).mockResolvedValue({
      sessions: [session({ session_id: 'feedface0000', name: null })],
    });
    renderWithProviders(<RecentSessions providerId="anthropic" accountId="me@example.com" />);
    expect(await screen.findByText('feedface')).toHaveAttribute('title', 'feedface0000');
  });

  it('truncates a very long session name', async () => {
    const name = 'x'.repeat(200);
    vi.mocked(api.fetchSessions).mockResolvedValue({
      sessions: [session({ session_id: 'feedface0000', name })],
    });
    renderWithProviders(<RecentSessions providerId="anthropic" accountId="me@example.com" />);
    expect(await screen.findByText(name)).toHaveClass('truncate');
  });

  it('shows the empty state with no sessions', async () => {
    vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [] });
    renderWithProviders(<RecentSessions providerId="anthropic" accountId="me@example.com" />);
    expect(await screen.findByText(/no sessions yet/i)).toBeInTheDocument();
  });

  it('labels the originating sidecar when more than one host feeds the fleet', async () => {
    vi.mocked(api.fetchSessions).mockResolvedValue({
      sessions: [session({ session_id: 'feedface0000', sidecar_id: 'laptop' })],
    });
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        { sidecar_id: 'laptop', custom_name: 'My Laptop' },
        { sidecar_id: 'desktop', hostname: 'work-desktop' },
      ],
    });
    renderWithProviders(<RecentSessions providerId="anthropic" accountId="me@example.com" />);
    expect(await screen.findByText('My Laptop')).toBeInTheDocument();
  });

  it('hides the sidecar label on a single-host fleet', async () => {
    vi.mocked(api.fetchSessions).mockResolvedValue({
      sessions: [session({ session_id: 'feedface0000', sidecar_id: 'laptop' })],
    });
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [{ sidecar_id: 'laptop', custom_name: 'My Laptop' }],
    });
    renderWithProviders(<RecentSessions providerId="anthropic" accountId="me@example.com" />);
    await screen.findByText('feedface');
    expect(screen.queryByText('My Laptop')).not.toBeInTheDocument();
  });
});
