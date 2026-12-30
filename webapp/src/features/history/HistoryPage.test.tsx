import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type {
  FleetEntry,
  FleetResponse,
  HistoryChartResponse,
  HistoryDeltas,
  HistoryWindowRow,
  LimitCard,
} from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { HistoryPage } from './HistoryPage';
import * as api from '@/api/endpoints';

vi.mock('@/api/endpoints');
// Stub the chart so jsdom never touches canvas; the option-builder still runs
// because HistoryChart imports this same module.
vi.mock('@/components/charts/EChart', () => ({
  EChart: () => <div data-testid="echart" />,
}));
// useChartTokens reads the theme context; stub the theme bridge so the page
// renders without a ThemeProvider wrapper. The rest of the module stays real:
// the chart caps its series with the helpers it exports.
vi.mock('@/components/charts/theme', async () => {
  const actual = await vi.importActual<typeof import('@/components/charts/theme')>(
    '@/components/charts/theme',
  );
  return {
    ...actual,
    useChartTokens: () => ({ series: ['#111'], accent: '#0af', fgMuted: '#888', axis: '#555' }),
    baseTooltip: () => ({}),
    baseAxisStyle: () => ({}),
  };
});

const card = (o: Partial<LimitCard> = {}): LimitCard => ({
  service_name: 'Claude',
  account_label: 'me',
  pct_used: 50,
  ...o,
});

const fleetEntry = (o: Partial<FleetEntry> = {}): FleetEntry => ({
  provider_id: 'claude',
  account_id: 'default',
  critical_gauge: card(),
  secondary_limits: [],
  ...o,
});

const fleetResponse = (entries: FleetEntry[]): FleetResponse => ({
  fleet: entries,
  generated_at: new Date().toISOString(),
});

const chartWithData: HistoryChartResponse = {
  series: [
    {
      key: 'claude:weekly',
      provider_id: 'claude',
      account_id: 'default',
      window_type: 'weekly',
      variant: '',
      model_id: '',
      label: 'Claude weekly',
      points: [{ ts: '2026-06-10T00:00:00Z', pct_used: 40 }],
    },
  ],
};

const deltas: HistoryDeltas = {
  token_delta_total: 12345,
  cost_delta_total: 6.5,
  critical_series_count: 2,
};

const windowRow = (o: Partial<HistoryWindowRow> = {}): HistoryWindowRow => ({
  provider_id: 'claude',
  account_id: 'default',
  service_name: 'Claude',
  window_type: 'weekly',
  window_start: '2026-06-01T00:00:00Z',
  window_end: '2026-06-08T00:00:00Z',
  is_open: false,
  pct_used: 75,
  tokens_total: 99999,
  cost_usd: 3.2,
  top_model: 'opus',
  ...o,
});

function primeDefaults() {
  vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
  vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
    providers: [{ provider_id: 'claude', name: 'Claude' } as never],
  });
  vi.mocked(api.fetchAnomalies).mockResolvedValue({
    as_of: new Date().toISOString(),
    lookback_days: 30,
    z_threshold: 3,
    anomalies: [],
  });
  vi.mocked(api.fetchHistoryChart).mockResolvedValue(chartWithData);
  vi.mocked(api.fetchHistoryDeltas).mockResolvedValue(deltas);
  vi.mocked(api.fetchHistoryWindows).mockResolvedValue({
    windows: [windowRow()],
    total: 1,
  });
  vi.mocked(api.fetchHistoryWindowDetail).mockResolvedValue({
    fill_series: [],
    fill_by_model: [],
    by_model: [],
  });
}

describe('HistoryPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    primeDefaults();
  });

  it('honours the legacy ?period= deep link', async () => {
    // The provider page already accepted ?period=; the same link must work
    // here, or it lands on the default window.
    renderWithProviders(<HistoryPage />, { route: '/history?period=2026-03' });
    expect(await screen.findByText('Tokens (March 2026)')).toBeInTheDocument();
  });

  it('renders the chart and the delta stat tiles', async () => {
    renderWithProviders(<HistoryPage />);
    expect(await screen.findByTestId('echart')).toBeInTheDocument();
    expect(screen.getByText(/Tokens \(Last 7 days\)/)).toBeInTheDocument();
    expect(screen.getByText(/Cost \(Last 7 days\)/)).toBeInTheDocument();
    expect(screen.getByText('Critical series')).toBeInTheDocument();
  });

  it('renders a window row in the quota-windows table', async () => {
    renderWithProviders(<HistoryPage />);
    expect(await screen.findByText('Quota windows')).toBeInTheDocument();
    // Service column shows the provider name; top_model shows in a column.
    expect(await screen.findByText('opus')).toBeInTheDocument();
  });

  it('opens the window detail sheet when a row is clicked', async () => {
    renderWithProviders(<HistoryPage />);
    const cell = await screen.findByText('opus');
    const row = cell.closest('tr')!;
    await userEvent.click(row);
    // Sheet title = "Claude · weekly".
    expect(await screen.findByText(/Claude · weekly/)).toBeInTheDocument();
  });

  it('opens the window detail sheet from the keyboard', async () => {
    // A click-only row was unreachable: the window name is a real button, so
    // Enter and Space open the sheet without hand-rolled key handling.
    renderWithProviders(<HistoryPage />);
    const open = await screen.findByRole('button', {
      name: /open details for the claude window/i,
    });
    expect(open).toHaveAttribute('aria-haspopup', 'dialog');
    open.focus();
    await userEvent.keyboard('{Enter}');
    expect(await screen.findByText(/Claude · weekly/)).toBeInTheDocument();
  });

  it('shows the no-data state when the chart has no points', async () => {
    vi.mocked(api.fetchHistoryChart).mockResolvedValue({ series: [], bars: [] });
    renderWithProviders(<HistoryPage />);
    expect(await screen.findByText(/no data points in this range/i)).toBeInTheDocument();
  });

  it('shows the empty windows state when none are returned', async () => {
    vi.mocked(api.fetchHistoryWindows).mockResolvedValue({ windows: [], total: 0 });
    renderWithProviders(<HistoryPage />);
    expect(await screen.findByText(/no windows in this range/i)).toBeInTheDocument();
  });

  it('pages to windows past the first page and back to page one on a new range', async () => {
    vi.mocked(api.fetchHistoryWindows).mockImplementation(async (params = {}) => ({
      windows: [windowRow({ top_model: `model-page-${params.page}` })],
      total: 51,
    }));
    renderWithProviders(<HistoryPage />);
    expect(await screen.findByText('model-page-1')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Newer' })).toBeDisabled();

    await userEvent.click(screen.getByRole('button', { name: 'Older' }));
    expect(await screen.findByText('model-page-2')).toBeInTheDocument();
    expect(screen.getByText('Page 2 of 2 · 51 windows')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Older' })).toBeDisabled();

    await userEvent.click(screen.getByRole('button', { name: 'Last 7 days' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Last 30 days' }));
    expect(await screen.findByText('model-page-1')).toBeInTheDocument();
    expect(api.fetchHistoryWindows).not.toHaveBeenCalledWith(
      expect.objectContaining({ days: 30, page: 2 }),
    );
  });

  it('returns to the first page when the account changes', async () => {
    const second = fleetEntry({
      account_id: 'second',
      critical_gauge: card({ account_label: 'second' }),
    });
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry(), second]));
    vi.mocked(api.fetchHistoryWindows).mockResolvedValue({
      windows: [windowRow()],
      total: 51,
    });
    renderWithProviders(<HistoryPage />);
    await userEvent.click(await screen.findByRole('button', { name: 'Older' }));
    await userEvent.click(screen.getByRole('combobox', { name: 'Account' }));
    await userEvent.click(screen.getByRole('option', { name: 'Claude — second' }));
    expect(await screen.findByText('Page 1 of 2 · 51 windows')).toBeInTheDocument();
    expect(api.fetchHistoryWindows).not.toHaveBeenCalledWith(
      expect.objectContaining({ account_id: 'second', page: 2 }),
    );
  });

  it('forgets a removed account even if it later returns', async () => {
    const first = fleetEntry();
    const second = fleetEntry({ account_id: 'second', critical_gauge: card({ account_label: 'second' }) });
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([first, second]));
    const { client } = renderWithProviders(<HistoryPage />);
    const account = screen.getByRole('combobox', { name: 'Account' });

    await waitFor(() => expect(account).toHaveTextContent('Claude — me'));
    await userEvent.click(account);
    await userEvent.click(screen.getByRole('option', { name: 'Claude — second' }));
    expect(account).toHaveTextContent('Claude — second');

    act(() => { client.setQueryData(['usage', 'fleet'], fleetResponse([first])); });
    await waitFor(() => expect(account).toHaveTextContent('Claude — me'));

    act(() => { client.setQueryData(['usage', 'fleet'], fleetResponse([first, second])); });
    await userEvent.click(account);
    expect(screen.getByRole('option', { name: 'Claude — second' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Claude — me' })).toHaveAttribute('aria-selected', 'true');
  });

  it('switches the time range, refetching the chart for the new window', async () => {
    renderWithProviders(<HistoryPage />);
    await screen.findByTestId('echart');
    await userEvent.click(screen.getByRole('button', { name: 'Last 7 days' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Last 30 days' }));
    // The deltas/chart hooks key on `days`; a 30d refetch must fire.
    expect(api.fetchHistoryDeltas).toHaveBeenCalledWith(
      expect.objectContaining({ days: 30 }),
    );
  });

  it('switches the metric to tokens', async () => {
    renderWithProviders(<HistoryPage />);
    await screen.findByTestId('echart');
    // Scope to the chart's metric toggle by its aria-label to stay robust.
    const metricGroup = screen.getByRole('group', { name: 'Chart metric' });
    await userEvent.click(within(metricGroup).getByRole('radio', { name: 'Tokens' }));
    expect(api.fetchHistoryChart).toHaveBeenCalledWith(
      expect.objectContaining({ metric: 'tokens' }),
    );
  });

  it('renders the anomalies table when spikes exist', async () => {
    vi.mocked(api.fetchAnomalies).mockResolvedValue({
      as_of: new Date().toISOString(),
      lookback_days: 30,
      z_threshold: 3,
      anomalies: [
        {
          provider_id: 'claude',
          account_id: 'default',
          model_id: 'opus',
          today_tokens: 1000,
          today_cost_usd: 2,
          historical_mean_tokens: 100,
          historical_stddev_tokens: 10,
          z_score_tokens: 5.4,
          verdict: 'spike',
        },
      ],
    });
    renderWithProviders(<HistoryPage />);
    const heading = await screen.findByText(/anomalies \(today vs/i);
    const table = heading.closest('div')!.parentElement!;
    expect(within(table).getByText(/5\.4σ/)).toBeInTheDocument();
  });

  it('subtracts cache totals from stat tiles when exclude-cache is toggled', async () => {
    vi.mocked(api.fetchHistoryDeltas).mockResolvedValue({
      token_delta_total: 10000,
      token_cache_total: 3000,
      cost_delta_total: 10.0,
      cost_cache_total: 2.5,
      critical_series_count: 1,
      series_sampled: 1,
      provider_token_deltas: {},
      token_input_total: 4000,
      token_output_total: 2000,
      token_reasoning_total: 500,
      token_cache_read_total: 2000,
      token_cache_create_total: 1000,
    });
    renderWithProviders(<HistoryPage />);
    // Wait for the chart to load (indicates async data has arrived)
    await screen.findByTestId('echart');
    // Wait a tick for React to flush
    await new Promise((r) => setTimeout(r, 10));
    // Before toggle: tiles show cache-inclusive totals (10K tokens, $10.00)
    expect(screen.getByText('10K')).toBeInTheDocument();
    expect(screen.getByText('$10.00')).toBeInTheDocument();
    // Toggle exclude cache (Radix Switch has role="switch")
    await userEvent.click(screen.getByRole('switch', { name: /exclude cache/i }));
    // After toggle: tiles subtract cache (7K tokens, $7.50)
    expect(screen.getByText('7K')).toBeInTheDocument();
    expect(screen.getByText('$7.50')).toBeInTheDocument();
  });
  it('shows an error with a retry when the chart request fails', async () => {
    // A failed request must not read as "no data points in this range".
    vi.mocked(api.fetchHistoryChart).mockRejectedValue(new Error('boom'));
    renderWithProviders(<HistoryPage />);
    expect(await screen.findByText(/could not load this data/i)).toBeInTheDocument();
    expect(screen.getByText('boom')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
  });

  it('keeps a fallback description when the chart error has no message', async () => {
    vi.mocked(api.fetchHistoryChart).mockRejectedValue({ message: '' });
    renderWithProviders(<HistoryPage />);
    expect(await screen.findByText(/could not load this data/i)).toBeInTheDocument();
    expect(screen.getByText('Could not load the usage history')).toBeInTheDocument();
  });

  it('shows an error with a retry when the quota windows request fails', async () => {
    // Same for the window archive: a failure must not read as "no windows in
    // this range".
    vi.mocked(api.fetchHistoryWindows).mockRejectedValue(new Error('windows boom'));
    renderWithProviders(<HistoryPage />);
    expect(await screen.findByText(/could not load the quota windows/i)).toBeInTheDocument();
    expect(screen.getByText('windows boom')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
  });
});
