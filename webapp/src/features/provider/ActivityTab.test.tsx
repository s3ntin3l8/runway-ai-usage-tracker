import { screen, waitFor } from '@testing-library/react';
import { renderWithProviders } from '@/test/utils';
import { ActivityTab } from './ActivityTab';
import { ACTIVITY_TOP_SESSIONS_N } from './queries';
import * as api from '@/api/endpoints';
import {
  currentPeriod,
  cumulativeResponse,
  emptyCumulative,
  heatmapResponse,
  historyChart,
  pastPeriod,
  rollingScope,
  session,
} from './test-fixtures';

vi.mock('@/api/endpoints');
vi.mock('@/components/charts/TokenDonut', () => ({
  TokenDonut: () => <div data-testid="token-donut" />,
}));
vi.mock('@/components/charts/ModelDonut', () => ({
  ModelDonut: () => <div data-testid="model-donut" />,
}));
vi.mock('@/components/charts/UsageHeatmap', () => ({
  UsageHeatmap: () => <div data-testid="heatmap" />,
}));
vi.mock('@/features/history/HistoryChart', () => ({
  HistoryChart: () => <div data-testid="history-chart" />,
}));
vi.mock('@/features/insights/TopProjectsCard', () => ({
  TopProjectsCard: () => <div data-testid="top-projects-card" />,
}));

describe('ActivityTab', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchHistoryChart).mockResolvedValue(historyChart(true));
  });

  it('renders token composition and per-model donuts with month data', async () => {
    vi.mocked(api.fetchCumulative).mockResolvedValue(cumulativeResponse());
    vi.mocked(api.fetchHeatmap).mockResolvedValue(heatmapResponse(true));
    vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [session()] });
    renderWithProviders(
      <ActivityTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} />,
    );

    expect(await screen.findByText(/^Token composition ·/)).toBeInTheDocument();
    expect(await screen.findByTestId('token-donut')).toBeInTheDocument();
    expect(await screen.findByTestId('model-donut')).toBeInTheDocument();
  });

  it('renders the heatmap when there is activity', async () => {
    vi.mocked(api.fetchCumulative).mockResolvedValue(cumulativeResponse());
    vi.mocked(api.fetchHeatmap).mockResolvedValue(heatmapResponse(true));
    vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [] });
    renderWithProviders(
      <ActivityTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} />,
    );
    expect(await screen.findByTestId('heatmap')).toBeInTheDocument();
  });

  it('shows empty messages when there is no month or heatmap data', async () => {
    vi.mocked(api.fetchCumulative).mockResolvedValue(emptyCumulative());
    vi.mocked(api.fetchHeatmap).mockResolvedValue(heatmapResponse(false));
    vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [] });
    renderWithProviders(
      <ActivityTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} />,
    );

    expect(await screen.findByText(/no usage recorded in/i)).toBeInTheDocument();
    expect(await screen.findByText(/no event activity in/i)).toBeInTheDocument();
    expect(await screen.findByText(/no sessions recorded/i)).toBeInTheDocument();
  });

  it('shows the empty-composition message when the bucket has no tokens', async () => {
    // Bucket exists but every token component is 0 — without the hasTokenData
    // gate this would mount an empty donut ring instead of the placeholder.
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
    vi.mocked(api.fetchHeatmap).mockResolvedValue(heatmapResponse(false));
    vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [] });
    renderWithProviders(
      <ActivityTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} />,
    );
    expect(await screen.findByText(/no usage recorded in/i)).toBeInTheDocument();
    expect(screen.queryByTestId('token-donut')).not.toBeInTheDocument();
  });

  it('renders the top-sessions table when sessions exist', async () => {
    vi.mocked(api.fetchCumulative).mockResolvedValue(cumulativeResponse());
    vi.mocked(api.fetchHeatmap).mockResolvedValue(heatmapResponse(true));
    vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [session()] });
    renderWithProviders(
      <ActivityTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} />,
    );
    // The card's title states how many sessions the list holds, not the cap
    // it could have held — one session came back, so there is one.
    expect(await screen.findByText(/^Top 1 session ·/)).toBeInTheDocument();
    expect(await screen.findByText('Session')).toBeInTheDocument();
  });

  it('states the cap when the session list is full', async () => {
    vi.mocked(api.fetchCumulative).mockResolvedValue(cumulativeResponse());
    vi.mocked(api.fetchHeatmap).mockResolvedValue(heatmapResponse(true));
    // A full page means the list may have been truncated, so the title says
    // the cap rather than claiming this is all of them.
    vi.mocked(api.fetchSessions).mockResolvedValue({
      sessions: Array.from({ length: ACTIVITY_TOP_SESSIONS_N }, () => session()),
    });
    renderWithProviders(
      <ActivityTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} />,
    );
    expect(
      await screen.findByText(new RegExp(`^Top ${ACTIVITY_TOP_SESSIONS_N} sessions ·`)),
    ).toBeInTheDocument();
  });

  it('scopes heatmap and sessions to the selected past month', async () => {
    vi.mocked(api.fetchCumulative).mockResolvedValue(cumulativeResponse());
    vi.mocked(api.fetchHeatmap).mockResolvedValue(heatmapResponse(true));
    vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [] });
    const period = pastPeriod('2026-01');
    renderWithProviders(
      <ActivityTab providerId="anthropic" accountId="me@example.com" scope={period} />,
    );

    await waitFor(() =>
      expect(api.fetchHeatmap).toHaveBeenCalledWith(
        expect.objectContaining({ since: period.range.resolve().since, until: period.range.resolve().until }),
      ),
    );
    // A past month reads the tz-correct month-scoped cumulative bucket.
    expect(api.fetchCumulative).toHaveBeenCalledWith(
      expect.objectContaining({ period_type: 'month', period_key: '2026-01' }),
    );
    expect(api.fetchSessions).toHaveBeenCalledWith(
      expect.objectContaining({ since: period.range.resolve().since, until: period.range.resolve().until }),
    );
  });

  it('scopes every panel to a rolling window via the range cumulative endpoint', async () => {
    vi.mocked(api.fetchCumulative).mockResolvedValue(cumulativeResponse());
    vi.mocked(api.fetchHeatmap).mockResolvedValue(heatmapResponse(true));
    vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [] });
    // A rolling window ends at the time of the fetch: hold the clock to compare.
    vi.useFakeTimers({ toFake: ['Date'] });
    const scope = rollingScope(30);
    renderWithProviders(
      <ActivityTab providerId="anthropic" accountId="me@example.com" scope={scope} />,
    );

    // A rolling window aggregates the donuts live over [since, until) rather than
    // reading a calendar-month bucket.
    await waitFor(() =>
      expect(api.fetchCumulative).toHaveBeenCalledWith(
        expect.objectContaining({ since: scope.range.resolve().since, until: scope.range.resolve().until }),
      ),
    );
    expect(api.fetchCumulative).not.toHaveBeenCalledWith(
      expect.objectContaining({ period_type: 'month' }),
    );
    expect(api.fetchHeatmap).toHaveBeenCalledWith(
      expect.objectContaining({ since: scope.range.resolve().since, until: scope.range.resolve().until }),
    );
    expect((await screen.findAllByText(/Last 30 days/)).length).toBeGreaterThan(0);
    vi.useRealTimers();
  });
});
