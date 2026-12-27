import { screen, waitFor, within } from '@testing-library/react';
import { renderWithProviders } from '@/test/utils';
import { OverviewTab } from './OverviewTab';
import * as api from '@/api/endpoints';
import { resolveScope } from './period';
import {
  anomaliesResponse,
  costForecast,
  cumulativeResponse,
  emptyCumulative,
  emptyEvents,
  fleetEntry,
  forecastEntry,
  forecastResponse,
  historyChart,
  limitCard,
  pastPeriod,
  session,
} from './test-fixtures';

vi.mock('@/api/endpoints');

// The default scope — what ProviderPage renders with `?range=` omitted.
const scope = resolveScope({ days: 7 });

// Chart leaves render ECharts (no canvas in jsdom): stub to a marker.
vi.mock('@/components/charts/TrajectoryChart', () => ({
  TrajectoryChart: () => <div data-testid="trajectory" />,
}));
vi.mock('@/components/charts/TokenDonut', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/components/charts/TokenDonut')>()),
  TokenDonut: () => <div data-testid="token-donut" />,
}));
vi.mock('@/components/charts/ModelDonut', () => ({
  // Print the keys it was given so a test can see what the legend would say.
  ModelDonut: ({ byModel }: { byModel: Record<string, unknown> }) => (
    <div data-testid="model-donut" data-keys={Object.keys(byModel).join('|')} />
  ),
}));
vi.mock('@/features/history/HistoryChart', () => ({
  HistoryChart: () => <div data-testid="history-chart" />,
}));

function mockAll() {
  vi.mocked(api.fetchForecast).mockResolvedValue(forecastResponse([forecastEntry()]));
  vi.mocked(api.fetchCostForecast).mockResolvedValue(costForecast());
  vi.mocked(api.fetchCumulative).mockResolvedValue(cumulativeResponse());
  vi.mocked(api.fetchAnomalies).mockResolvedValue(anomaliesResponse());
  vi.mocked(api.fetchEvents).mockResolvedValue(emptyEvents());
  vi.mocked(api.fetchHistoryChart).mockResolvedValue(historyChart(true));
  vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [] });
  vi.mocked(api.fetchSourceApps).mockResolvedValue({
    apps: [],
    metric: 'tokens',
    generated_at: '2026-10-20T12:00:00Z',
  });
}

const tokenMixRow = () =>
  screen.getByText(/^Token mix/).closest('.grid') as HTMLElement;

const tokenMixCard = () => screen.getByText(/^Token mix/).closest('.rounded-md') as HTMLElement;
const appsCard = () => screen.getByText(/^Tokens by app/).closest('.rounded-md') as HTMLElement;

describe('OverviewTab', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockAll();
  });

  it('renders the KPI strip and quota windows', async () => {
    renderWithProviders(<OverviewTab entry={fleetEntry()} scope={scope} />);
    expect(await screen.findByText('Quota windows')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Weekly' })).toBeInTheDocument();
    // KPI labels
    expect(screen.getByText('Current')).toBeInTheDocument();
    expect(screen.getByText('Cache hit · Last 7 days')).toBeInTheDocument();
  });

  // Pins OverviewTab's own copy of the three-way cumulative enable gates: the
  // default rolling scope must fetch only the range bucket, a past-month scope
  // only the month bucket — never both, never the wrong one.
  it('requests only the range bucket for the default rolling scope', async () => {
    renderWithProviders(<OverviewTab entry={fleetEntry()} scope={scope} />);
    expect(await screen.findByText('Cache hit · Last 7 days')).toBeInTheDocument();
    expect(api.fetchCumulative).toHaveBeenCalledWith(
      expect.objectContaining({ since: expect.any(String), until: expect.any(String) }),
    );
    expect(api.fetchCumulative).not.toHaveBeenCalledWith(
      expect.objectContaining({ period_type: expect.anything() }),
    );
  });

  it('requests only the month bucket for a past-month scope', async () => {
    // No reset time: the quota window's own usage is a separate range request.
    const entry = fleetEntry({ critical_gauge: limitCard({ reset_at: null }) });
    renderWithProviders(<OverviewTab entry={entry} scope={pastPeriod('2026-01')} />);
    expect(await screen.findByText('Cache hit · January 2026')).toBeInTheDocument();
    expect(api.fetchCumulative).toHaveBeenCalledWith(
      expect.objectContaining({ period_type: 'month', period_key: '2026-01' }),
    );
    expect(api.fetchCumulative).not.toHaveBeenCalledWith(
      expect.objectContaining({ since: expect.anything() }),
    );
  });

  it('shows the trajectory chart once a forecast resolves', async () => {
    renderWithProviders(<OverviewTab entry={fleetEntry()} scope={scope} />);
    expect(await screen.findAllByTestId('trajectory')).not.toHaveLength(0);
  });

  it('selects the critical gauge variant when pools share a window_type', async () => {
    // Antigravity shape: two pools (gemini/frontier) share window_type 'weekly'.
    // The empty frontier pool sorts first; a window_type-only match would pick
    // it (insufficient_data, no projection). findForecast must match the gauge's
    // own variant and surface the data-rich gemini forecast.
    vi.mocked(api.fetchForecast).mockResolvedValue(
      forecastResponse([
        forecastEntry({
          window_type: 'weekly',
          variant: 'frontier',
          status: 'insufficient_data',
          projected_pct: null,
        }),
        forecastEntry({
          window_type: 'weekly',
          variant: 'gemini',
          status: 'risk',
          projected_pct: 88,
        }),
      ]),
    );
    const entry = fleetEntry({
      critical_gauge: limitCard({ window_type: 'weekly', variant: 'gemini', pct_used: 49 }),
    });
    renderWithProviders(<OverviewTab entry={entry} scope={scope} />);
    // The quota card resolves the gemini forecast…
    expect(await screen.findAllByText('88%')).not.toHaveLength(0);
    // …and so does the "Projected at reset" KPI tile (ProviderKpis), which uses
    // the same selection logic and would otherwise show '—' for the empty pool.
    expect(await screen.findAllByText('88%')).toHaveLength(2);
  });

  it('renders the token-mix donut when there is month usage', async () => {
    renderWithProviders(<OverviewTab entry={fleetEntry()} scope={scope} />);
    expect(await screen.findByText('Token mix · Last 7 days')).toBeInTheDocument();
    expect(await screen.findAllByTestId('token-donut')).not.toHaveLength(0);
  });

  it('warns when a quota provider is represented only by local usage events', async () => {
    const entry = fleetEntry({
      provider_id: 'kimi_coding',
      server_collector_available: true,
      critical_gauge: limitCard({
        provider_id: 'kimi_coding',
        data_source: 'local',
        input_source: 'sidecar',
        is_unlimited: true,
        window_type: 'lifetime',
      }),
    });
    renderWithProviders(<OverviewTab entry={entry} scope={scope} />);
    expect(
      await screen.findByText(/usage events are available, but quota data has not been collected/i),
    ).toBeInTheDocument();
  });

  it('falls back to an empty token-mix message with no month bucket', async () => {
    vi.mocked(api.fetchCumulative).mockResolvedValue(emptyCumulative());
    renderWithProviders(<OverviewTab entry={fleetEntry()} scope={scope} />);
    await waitFor(() => expect(within(tokenMixCard()).getByText(/no usage in/i)).toBeInTheDocument());
  });

  it('falls back to an empty token-mix message when the month bucket has no tokens', async () => {
    // Bucket exists (the provider has quota data and is being scraped) but no
    // sidecar has fed any token events yet — a present-but-zero rollup would
    // otherwise render an empty donut ring.
    vi.mocked(api.fetchCumulative).mockResolvedValue(
      cumulativeResponse({
        cumulative: [
          {
            provider_id: 'anthropic',
            account_id: 'me@example.com',
            '2026-06': {
              tokens_input: 0,
              tokens_output: 0,
              tokens_cache_read: 0,
              tokens_cache_create: 0,
              tokens_reasoning: 0,
              msgs: 0,
            },
            lifetime: {},
          },
        ],
      }),
    );
    renderWithProviders(<OverviewTab entry={fleetEntry()} scope={scope} />);
    await waitFor(() => expect(within(tokenMixCard()).getByText(/no usage in/i)).toBeInTheDocument());
    expect(screen.queryAllByTestId('token-donut')).toHaveLength(0);
  });

  it('shows selected-range token usage from the selected range bucket', async () => {
    const tokenEntry = fleetEntry({
      critical_gauge: limitCard({
        pct_used: undefined,
        is_unlimited: true,
        token_usage: { input: 100, output: 50, reasoning: 10, cache_read: 700, cache_create: 140 },
      }),
    });

    const rangeResponse = cumulativeResponse({ current_month_key: 'range' });
    rangeResponse.cumulative[0].range = {
      tokens_input: 1000,
      tokens_output: 500,
      tokens_cache_read: 600,
      tokens_cache_create: 100,
      tokens_reasoning: 50,
      msgs: 12,
    };
    vi.mocked(api.fetchCumulative).mockResolvedValue(rangeResponse);

    const { unmount } = renderWithProviders(<OverviewTab entry={tokenEntry} scope={scope} />);
    const cardOff = (await screen.findByText('Token usage · Last 7 days')).closest('.rounded-md') as HTMLElement;
    expect(await within(cardOff).findByText('2.3K')).toBeInTheDocument();
    expect(within(cardOff).getByText(/12 messages/)).toBeInTheDocument();
    unmount();
  });

  it('uses the per-model active-window split when one sidecar feeds it', async () => {
    const entry = fleetEntry({
      critical_gauge: limitCard({ reset_at: '2026-06-08T00:00:00Z' }),
      window_aggregations: {
        longest: {
          window_type: 'weekly',
          window_start: '2026-06-01T00:00:00Z',
          window_end: '2026-06-08T00:00:00Z',
          token_usage: { input: 1, output: 1, total: 2 },
          by_model: { 'claude-opus': { tokens_input: 100, msgs: 2 } },
          by_sidecar: { laptop: { tokens_input: 100, msgs: 2 } },
        },
      },
    });
    renderWithProviders(<OverviewTab entry={entry} scope={scope} />);
    expect(await screen.findByText('Current window by model')).toBeInTheDocument();
  });

  it('switches to the per-source split with more than one sidecar', async () => {
    const entry = fleetEntry({
      critical_gauge: limitCard({ reset_at: '2026-06-08T00:00:00Z' }),
      window_aggregations: {
        longest: {
          window_type: 'weekly',
          window_start: '2026-06-01T00:00:00Z',
          window_end: '2026-06-08T00:00:00Z',
          token_usage: { input: 1, output: 1, total: 2 },
          by_model: { 'claude-opus': { tokens_input: 100 } },
          by_sidecar: { laptop: { tokens_input: 50 }, desktop: { tokens_input: 50 } },
        },
      },
    });
    renderWithProviders(<OverviewTab entry={entry} scope={scope} />);
    expect(await screen.findByText('Current window by source')).toBeInTheDocument();
  });

  it('names the machines in the per-source split instead of showing their ids', async () => {
    const deviceId = `device-${'7'.repeat(32)}`;
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        { sidecar_id: deviceId, hostname: 'desktop' },
        { sidecar_id: 'laptop', hostname: 'laptop', custom_name: 'Studio Mac' },
      ],
    });
    const entry = fleetEntry({
      critical_gauge: limitCard({ reset_at: '2026-06-08T00:00:00Z' }),
      window_aggregations: {
        longest: {
          window_type: 'weekly',
          window_start: '2026-06-01T00:00:00Z',
          window_end: '2026-06-08T00:00:00Z',
          token_usage: { input: 1, output: 1, total: 2 },
          by_model: { 'claude-opus': { tokens_input: 100 } },
          by_sidecar: { [deviceId]: { tokens_input: 50 }, laptop: { tokens_input: 50 } },
        },
      },
    });
    renderWithProviders(<OverviewTab entry={entry} scope={scope} />);

    await screen.findByText('Current window by source');
    await waitFor(() => expect(screen.getByTestId('model-donut')).toHaveAttribute('data-keys', 'desktop|Studio Mac'));
    expect(screen.getByTestId('model-donut').getAttribute('data-keys')).not.toContain('device-');
  });

  it('leaves a per-model split alone', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [{ sidecar_id: 'claude-opus', hostname: 'should-not-apply' }],
    });
    const entry = fleetEntry({
      critical_gauge: limitCard({ reset_at: '2026-06-08T00:00:00Z' }),
      window_aggregations: {
        longest: {
          window_type: 'weekly',
          window_start: '2026-06-01T00:00:00Z',
          window_end: '2026-06-08T00:00:00Z',
          token_usage: { input: 1, output: 1, total: 2 },
          by_model: { 'claude-opus': { tokens_input: 100 } },
          by_sidecar: { laptop: { tokens_input: 100 } },
        },
      },
    });
    renderWithProviders(<OverviewTab entry={entry} scope={scope} />);

    await screen.findByText('Current window by model');
    expect(screen.getByTestId('model-donut')).toHaveAttribute('data-keys', 'claude-opus');
  });

  it('renders recent sessions when present', async () => {
    vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [session()] });
    renderWithProviders(<OverviewTab entry={fleetEntry()} scope={scope} />);
    expect(await screen.findByText('Recent sessions · Last 7 days')).toBeInTheDocument();
  });

  // Several client apps can share one provider (MiniMax Code, OpenCode and a
  // plain API script can all spend the same MiniMax plan), so the provider id
  // alone can't say which app spent the quota.
  it('renders a per-app split when client apps reported usage', async () => {
    vi.mocked(api.fetchSourceApps).mockResolvedValue({
      apps: [
        {
          source_app: 'minimax_code',
          msgs: 5,
          tokens_total: 300,
          tokens_input: 200,
          tokens_output: 100,
          tokens_cache_read: 0,
          tokens_cache_create: 0,
          tokens_reasoning: 0,
          cost_usd: 0.1,
          cost_cache: 0,
          cost_input: 0.05,
          cost_output: 0.05,
          cost_cache_read: 0,
          cost_cache_create: 0,
          providers: ['minimax'],
        },
        {
          source_app: 'opencode',
          msgs: 1,
          tokens_total: 50,
          tokens_input: 50,
          tokens_output: 0,
          tokens_cache_read: 0,
          tokens_cache_create: 0,
          tokens_reasoning: 0,
          cost_usd: 0.01,
          cost_cache: 0,
          cost_input: 0.01,
          cost_output: 0,
          cost_cache_read: 0,
          cost_cache_create: 0,
          providers: ['minimax'],
        },
      ],
      metric: 'tokens',
      generated_at: '2026-10-20T12:00:00Z',
    });
    renderWithProviders(<OverviewTab entry={fleetEntry()} scope={scope} />);
    expect(await screen.findByText(/Tokens by app/)).toBeInTheDocument();
    // Beside the token mix, not on a row of its own.
    expect(within(tokenMixRow()).getByText(/Tokens by app/)).toBeInTheDocument();
  });

  const noApps = { apps: [], metric: 'tokens', generated_at: '2026-10-20T12:00:00Z' } as const;

  it('keeps the per-app card of a quota provider without app usage', async () => {
    vi.mocked(api.fetchSourceApps).mockResolvedValue({ ...noApps, apps: [] });
    renderWithProviders(<OverviewTab entry={fleetEntry()} scope={scope} />);
    // An empty card instead of a gap beside the token mix, or a jump on load.
    await waitFor(() =>
      expect(within(appsCard()).getByText('No usage in Last 7 days.')).toBeInTheDocument(),
    );
  });

  it('says so when the per-app usage could not be loaded', async () => {
    vi.mocked(api.fetchSourceApps).mockRejectedValue(new Error('down'));
    renderWithProviders(<OverviewTab entry={fleetEntry()} scope={scope} />);
    expect(await screen.findByText('Could not load the usage by app.')).toBeInTheDocument();
  });

  it('omits the per-app split of other providers when no app reported usage', async () => {
    vi.mocked(api.fetchSourceApps).mockResolvedValue({ ...noApps, apps: [] });
    const tokens = fleetEntry({
      critical_gauge: limitCard({ window_type: undefined, pct_used: undefined, unit_type: 'tokens' }),
    });
    renderWithProviders(<OverviewTab entry={tokens} scope={scope} />);
    expect(await screen.findByText('Token mix · Last 7 days')).toBeInTheDocument();
    expect(screen.queryByText(/Tokens by app/)).not.toBeInTheDocument();
  });
});
