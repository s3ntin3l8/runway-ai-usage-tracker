// The fleet poll re-renders the page every 30 s. With a rolling range that must
// not start new range-scoped queries, while each query's own refetch must still
// move the window with the clock.

import { act, waitFor } from '@testing-library/react';
import { Route, Routes } from 'react-router';
import type { Mock } from 'vitest';
import * as api from '@/api/endpoints';
import { makeQueryClient, renderWithProviders } from '@/test/utils';
import { ProviderPage } from './ProviderPage';
import {
  anomaliesResponse,
  costForecast,
  cumulativeResponse,
  emptyEvents,
  fleetEntry,
  fleetResponse,
  forecastEntry,
  forecastResponse,
  heatmapResponse,
  historyChart,
  limitCard,
  providerConfigs,
  sessionsPaginated,
} from './test-fixtures';

vi.mock('@/api/endpoints');

// Chart leaves render ECharts (no canvas in jsdom).
vi.mock('@/components/charts/TrajectoryChart', () => ({ TrajectoryChart: () => null }));
vi.mock('@/components/charts/TokenDonut', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/components/charts/TokenDonut')>()),
  TokenDonut: () => null,
}));
vi.mock('@/components/charts/ModelDonut', () => ({ ModelDonut: () => null }));
vi.mock('@/components/charts/CostDonut', () => ({ CostDonut: () => null }));
vi.mock('@/components/charts/UsageHeatmap', () => ({ UsageHeatmap: () => null }));
vi.mock('@/features/history/HistoryChart', () => ({ HistoryChart: () => null }));
vi.mock('@/features/insights/TopProjectsCard', () => ({ TopProjectsCard: () => null }));

const START = new Date('2026-06-14T12:00:00.000Z');
// One card for both fleet responses: a moved reset would be another quota window.
const ENTRY = fleetEntry({ critical_gauge: limitCard({ reset_at: '2026-06-16T00:00:00.000Z' }) });

const RANGE_FETCHERS = [
  api.fetchCumulative,
  api.fetchSessions,
  api.fetchSessionsPaginated,
  api.fetchEvents,
  api.fetchHistoryChart,
  api.fetchHeatmap,
  api.fetchSourceApps,
];
const callCounts = () => RANGE_FETCHERS.map((f) => vi.mocked(f).mock.calls.length);
const skeletons = () => document.querySelectorAll('.animate-shimmer').length;

beforeEach(() => {
  vi.clearAllMocks();
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(START);
  vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([ENTRY]));
  vi.mocked(api.fetchProviderConfigs).mockResolvedValue(providerConfigs() as never);
  vi.mocked(api.fetchForecast).mockResolvedValue(forecastResponse([forecastEntry()]));
  vi.mocked(api.fetchCostForecast).mockResolvedValue(costForecast());
  vi.mocked(api.fetchCumulative).mockResolvedValue(cumulativeResponse());
  vi.mocked(api.fetchAnomalies).mockResolvedValue(anomaliesResponse());
  vi.mocked(api.fetchEvents).mockResolvedValue(emptyEvents());
  vi.mocked(api.fetchEventRange).mockResolvedValue({ earliest: null, latest: null });
  vi.mocked(api.fetchHistoryChart).mockResolvedValue(historyChart(true));
  vi.mocked(api.fetchHeatmap).mockResolvedValue(heatmapResponse(true));
  vi.mocked(api.fetchSessions).mockResolvedValue({ sessions: [] });
  vi.mocked(api.fetchSessionsPaginated).mockResolvedValue(sessionsPaginated(1, 1));
  vi.mocked(api.fetchSourceApps).mockResolvedValue({
    apps: [],
    metric: 'tokens',
    generated_at: START.toISOString(),
  });
  vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [] });
});

afterEach(() => {
  vi.useRealTimers();
});

async function renderTab(tab: string) {
  const client = makeQueryClient();
  renderWithProviders(
    <Routes>
      <Route path="/provider/:providerId" element={<ProviderPage />} />
    </Routes>,
    { route: `/provider/anthropic?tab=${tab}`, client },
  );
  await waitFor(() => {
    expect(client.isFetching()).toBe(0);
    expect(callCounts().some((n) => n > 0)).toBe(true);
    expect(skeletons()).toBe(0);
  });
  return client;
}

describe.each(['overview', 'activity', 'sessions', 'events', 'cost'])(
  'ProviderPage polling, %s tab',
  (tab) => {
    it('does not refetch or show skeletons when a new fleet response arrives', async () => {
      const client = await renderTab(tab);
      const before = callCounts();

      // Hold any new request open, so a new query key would show its skeleton.
      for (const f of RANGE_FETCHERS) {
        (f as Mock).mockReturnValue(new Promise(() => {}));
      }
      vi.setSystemTime(new Date(START.getTime() + 30_000));
      vi.mocked(api.fetchFleetUsage).mockResolvedValue(
        fleetResponse([ENTRY]),
      );
      await act(async () => {
        await client.refetchQueries({ queryKey: ['usage', 'fleet'] });
        // React Query notifies the page on a timer: let it re-render first.
        await new Promise((resolve) => setTimeout(resolve, 10));
      });

      expect(api.fetchFleetUsage).toHaveBeenCalledTimes(2);
      expect(callCounts()).toEqual(before);
      expect(skeletons()).toBe(0);
    });
  },
);

describe('ProviderPage rolling window', () => {
  it('ends at the time of each refetch', async () => {
    const client = await renderTab('events');
    const later = new Date(START.getTime() + 60_000);
    vi.setSystemTime(later);
    await act(() => client.refetchQueries({ queryKey: ['usage', 'events'] }));

    expect(api.fetchEvents).toHaveBeenLastCalledWith(
      expect.objectContaining({
        since: new Date(later.getTime() - 7 * 86_400_000).toISOString(),
        until: later.toISOString(),
      }),
    );
  });
});
