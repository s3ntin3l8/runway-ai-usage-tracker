// The same buckets through each view's figure for "cost without cache": the
// donut slice, the Cost tab's table and tile, and the session views.

import { render, screen, within } from '@testing-library/react';
import type { CumulativeModelBucket } from '@/api/types';
import * as api from '@/api/endpoints';
import { CostDonut } from '@/components/charts/CostDonut';
import { ThemeProvider } from '@/hooks/useTheme';
import { bucketCost } from '@/lib/cost';
import { formatCost } from '@/lib/format';
import { renderWithProviders } from '@/test/utils';
import { CostTab } from './CostTab';
import { sessionCost } from './sessionMetrics';
import { costForecast, cumulativeResponse, currentPeriod, historyChart } from './test-fixtures';

const captured: { slices?: { name: string; value: number }[] } = {};
vi.mock('@/components/charts/EChart', () => ({
  EChart: ({ option }: { option: { series: { data: { name: string; value: number }[] }[] } }) => {
    captured.slices = option.series[0].data;
    return <div />;
  },
}));
vi.mock('@/api/endpoints');
vi.mock('@/features/history/HistoryChart', () => ({ HistoryChart: () => <div /> }));

const cases: [string, CumulativeModelBucket, number][] = [
  [
    'estimated only',
    { cost_usd: 10, cost_input: 4, cost_output: 2, cost_cache_read: 3, cost_cache_create: 1 },
    6,
  ],
  // A provider-reported total with no priced breakdown.
  ['reported only', { cost_usd: 8 }, 8],
  // A reported total that differs from the priced estimate (1 + 1 + 4).
  [
    'mixed',
    {
      cost_usd: 9,
      cost_input: 1,
      cost_output: 1,
      cost_cache_read: 3,
      cost_cache_create: 1,
      cost_cache: 4,
    },
    5,
  ],
];

describe.each(cases)('cost without cache: %s', (_, bucket, expected) => {
  beforeEach(() => {
    vi.clearAllMocks();
    captured.slices = undefined;
    localStorage.setItem('runway_exclude_cache', '1');
  });

  afterEach(() => localStorage.clear());

  it('is the same for a session and its model rows', () => {
    const split = { model_id: 'm', ...bucket };
    expect(bucketCost(bucket, true)).toBe(expected);
    expect(sessionCost({ session_id: 's', ...bucket }, true)).toBe(expected);
    expect(sessionCost({ session_id: 's', by_model: [split] }, true)).toBe(expected);
  });

  it('is the size of the donut slice', () => {
    render(<CostDonut data={{ m: bucket }} excludeCache />, { wrapper: ThemeProvider });
    expect(captured.slices).toEqual([{ name: 'm', value: expected }]);
  });

  it('is what the Cost tab shows', async () => {
    const response = cumulativeResponse();
    response.cumulative[0].lifetime = bucket;
    response.cumulative[0][response.current_month_key] = { ...bucket, by_model: { m: bucket } };
    vi.mocked(api.fetchCostForecast).mockResolvedValue(costForecast());
    vi.mocked(api.fetchCumulative).mockResolvedValue(response);
    vi.mocked(api.fetchHistoryChart).mockResolvedValue(historyChart(true));
    renderWithProviders(
      <ThemeProvider>
        <CostTab providerId="anthropic" accountId="me@example.com" scope={currentPeriod()} />
      </ThemeProvider>,
    );

    const row = (await screen.findByText('m')).closest('tr')!;
    expect(within(row).getByText(formatCost(expected))).toBeInTheDocument();
    const tile = screen.getByText('Cost (lifetime)').parentElement!;
    expect(within(tile).getByText(formatCost(expected))).toBeInTheDocument();
  });
});
