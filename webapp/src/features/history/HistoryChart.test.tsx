import { render, screen } from '@testing-library/react';
import type { HistoryChartResponse } from '@/api/types';
import { formatTokens } from '@/lib/format';
import { HistoryChart } from './HistoryChart';

// Capture the option the chart builds so we can assert the branch logic
// without a real ECharts instance.
let lastOption: Record<string, unknown> | null = null;
vi.mock('@/components/charts/EChart', () => ({
  EChart: ({ option }: { option: Record<string, unknown> }) => {
    lastOption = option;
    return <div data-testid="echart" />;
  },
}));
vi.mock('@/components/charts/theme', async () => {
  // The real cap helpers stay: the tests below assert on the cap itself, not
  // on a copy of it. Only the tokens and the option fragments are stubbed.
  const actual = await vi.importActual<typeof import('@/components/charts/theme')>(
    '@/components/charts/theme',
  );
  return {
    ...actual,
    useChartTokens: () => ({
      series: ['#a', '#b', '#c', '#d', '#e', '#f'],
      accent: '#0af',
      fgMuted: '#888',
      axis: '#555',
      fontFamily: 'sans',
    }),
    baseTooltip: () => ({}),
    baseAxisStyle: () => ({}),
  };
});

type BarSeries = { name: string; data: number[]; itemStyle: { color: string } }[];

const SEGMENT_LABELS = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h'];

// Eight segment labels in one bucket: the values run 10 … 80, and the two
// labels past the palette size carry a cache portion of their own.
function barData(): HistoryChartResponse {
  return {
    bars: [
      {
        date: '2026-06-10',
        ts: '2026-06-10T00:00:00Z',
        segments: SEGMENT_LABELS.map((label, i) => ({
          provider_id: 'claude',
          model_id: label,
          label,
          value: (i + 1) * 10,
          value_cache: label === 'g' ? 20 : label === 'h' ? 30 : 0,
        })),
      },
    ],
  };
}

function percentData(count: number): HistoryChartResponse {
  return {
    series: Array.from({ length: count }, (_, i) => ({
      key: `k${i}`,
      provider_id: 'claude',
      account_id: 'default',
      window_type: 'weekly',
      variant: '',
      model_id: `m${i}`,
      label: `series ${i}`,
      points: [{ ts: '2026-06-10T00:00:00Z', pct_used: 10 }],
    })),
  };
}

describe('HistoryChart', () => {
  beforeEach(() => {
    lastOption = null;
  });

  it('builds line series for the percent metric', () => {
    const data: HistoryChartResponse = {
      series: [
        {
          key: 'k',
          provider_id: 'claude',
          account_id: 'default',
          window_type: 'weekly',
          variant: '',
          model_id: '',
          label: 'Claude weekly',
          points: [
            { ts: '2026-06-10T00:00:00Z', pct_used: 40 },
            { ts: '2026-06-11T00:00:00Z', pct_used: 55 },
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="percent" />);
    const series = (lastOption as { series: { type: string }[] }).series;
    expect(series[0].type).toBe('line');
  });

  it('builds stacked bars for the tokens metric', () => {
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [
            { provider_id: 'claude', model_id: 'opus', label: 'opus', value: 100 },
            { provider_id: 'claude', model_id: 'sonnet', label: 'sonnet', value: 50 },
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="tokens" />);
    const series = (lastOption as { series: { type: string; stack: string }[] }).series;
    expect(series[0].type).toBe('bar');
    expect(series[0].stack).toBe('total');
  });

  it('subtracts value_cache from token bars when excludeCache is set', () => {
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [
            { provider_id: 'claude', model_id: 'opus', label: 'opus', value: 100, value_cache: 30 },
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="tokens" excludeCache />);
    const series = (lastOption as { series: { data: number[] }[] }).series;
    expect(series[0].data[0]).toBe(70);
  });

  it('keeps the full token value when excludeCache is off', () => {
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [
            { provider_id: 'claude', model_id: 'opus', label: 'opus', value: 100, value_cache: 30 },
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="tokens" />);
    const series = (lastOption as { series: { data: number[] }[] }).series;
    expect(series[0].data[0]).toBe(100);
  });

  it('builds bars for the cost metric (currency value formatter)', () => {
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [{ provider_id: 'claude', model_id: 'opus', label: 'opus', value: 3.5 }],
        },
      ],
    };
    render(<HistoryChart data={data} metric="cost" />);
    expect((lastOption as { series: unknown[] }).series).toHaveLength(1);
  });

  it('renders a missing cost bucket as a dash rather than zero', () => {
    // The audit finding: a null bucket rendered "$0.00", which reads as a
    // real measurement of no spend instead of a bucket with no data.
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [{ provider_id: 'claude', model_id: 'opus', label: 'opus', value: 3.5 }],
        },
        {
          date: '2026-06-11',
          ts: '2026-06-11T00:00:00Z',
          segments: [
            { provider_id: 'claude', model_id: 'sonnet', label: 'sonnet', value: 1.25 },
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="cost" />);
    const series = (lastOption as { series: { data: (number | null)[] }[] }).series;
    // The opus series has no segment in the second bucket. That bucket is
    // missing, so it must not be drawn as a zero-height bar — the chart has
    // to produce the null the formatter renders as a dash.
    expect(series[0].data).toEqual([3.5, null]);
    const tooltip = (
      lastOption as {
        tooltip: {
          formatter: (
            params: { seriesName: string; value: number | null; dataIndex: number }[],
          ) => string;
        };
      }
    ).tooltip;
    expect(tooltip.formatter([{ seriesName: 'opus', value: null, dataIndex: 1 }])).toContain(
      'opus: —',
    );
    expect(tooltip.formatter([{ seriesName: 'opus', value: 0, dataIndex: 0 }])).toContain(
      'opus: $0.00',
    );
    expect(tooltip.formatter([{ seriesName: 'opus', value: 3.5, dataIndex: 0 }])).toContain(
      'opus: $3.50',
    );
  });

  it('leaves a missing bucket out of the series rather than drawing it as zero', () => {
    // The formatter can say "—", but only if the data actually carries a
    // null. A zero in the series is a measurement of nothing spent, and the
    // bar would be drawn at zero height as though the bucket had been
    // measured.
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [{ provider_id: 'claude', model_id: 'opus', label: 'opus', value: 3.5 }],
        },
        {
          date: '2026-06-11',
          ts: '2026-06-11T00:00:00Z',
          segments: [
            { provider_id: 'claude', model_id: 'sonnet', label: 'sonnet', value: 1.25 },
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="cost" />);
    const series = (lastOption as { series: { data: (number | null)[] }[] }).series;
    // The opus series has no segment in the second bucket. That bucket is
    // missing, so it must not be drawn as a zero-height bar — the chart has
    // to produce the null the formatter renders as a dash.
    expect(series[0].data).toEqual([3.5, null]);
  });

  it('subtracts value_cache (cache cost) from cost bars when excludeCache is set', () => {
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [
            { provider_id: 'claude', model_id: 'opus', label: 'opus', value: 3.5, value_cache: 2 },
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="cost" excludeCache />);
    const series = (lastOption as { series: { data: number[] }[] }).series;
    expect(series[0].data[0]).toBe(1.5);
  });

  it('keeps the full cost when excludeCache is off', () => {
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [
            { provider_id: 'claude', model_id: 'opus', label: 'opus', value: 3.5, value_cache: 2 },
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="cost" />);
    const series = (lastOption as { series: { data: number[] }[] }).series;
    expect(series[0].data[0]).toBe(3.5);
  });
});

describe('HistoryChart series cap', () => {
  beforeEach(() => {
    lastOption = null;
  });

  it('gives the six largest segments their own colour and aggregates the rest', () => {
    render(<HistoryChart data={barData()} metric="tokens" />);
    const series = (lastOption as { series: BarSeries }).series;
    // Six coloured segments plus one "Other" segment, never seven coloured
    // ones (the old code repeated the first colour for the seventh).
    expect(series).toHaveLength(7);
    expect(series.slice(0, 6).map((s) => s.name)).toEqual(['h', 'g', 'f', 'e', 'd', 'c']);
    expect(series[6].name).toBe('Other (2)');
    const colours = series.slice(0, 6).map((s) => s.itemStyle.color);
    expect(new Set(colours).size).toBe(6);
  });

  it('sums the aggregated segments into the "Other" segment', () => {
    render(<HistoryChart data={barData()} metric="tokens" />);
    const series = (lastOption as { series: BarSeries }).series;
    // 'a' (10) and 'b' (20) share the aggregate.
    expect(series[6].data).toEqual([30]);
  });

  it('excludes the cache portion from the aggregate as well', () => {
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [
            { provider_id: 'claude', model_id: 'a', label: 'a', value: 100 },
            { provider_id: 'claude', model_id: 'b', label: 'b', value: 90 },
            { provider_id: 'claude', model_id: 'c', label: 'c', value: 80 },
            { provider_id: 'claude', model_id: 'd', label: 'd', value: 70 },
            { provider_id: 'claude', model_id: 'e', label: 'e', value: 60 },
            { provider_id: 'claude', model_id: 'f', label: 'f', value: 50 },
            { provider_id: 'claude', model_id: 'g', label: 'g', value: 40, value_cache: 20 },
            { provider_id: 'claude', model_id: 'h', label: 'h', value: 30, value_cache: 10 },
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="tokens" excludeCache />);
    const series = (lastOption as { series: BarSeries }).series;
    // 'g' (40 - 20) and 'h' (30 - 10).
    expect(series[6].data).toEqual([40]);
    // The drawn segments keep their own exclusion.
    expect(series[0].data).toEqual([100]);
  });

  it('ranks segments by total so a large later model keeps its own colour', () => {
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [
            { provider_id: 'xai', model_id: 'tiny', label: 'xai · tiny', value: 1 },
            ...['auto', 'big-2', 'big-3', 'big-4', 'big-5', 'big-6'].map((model, i) => ({
              provider_id: 'xai',
              model_id: model,
              label: `xai · ${model}`,
              value: 100 - i,
            })),
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="tokens" />);
    const series = (lastOption as { series: BarSeries }).series;
    expect(series.map((s) => s.name)).toEqual([
      'xai · auto',
      'xai · big-2',
      'xai · big-3',
      'xai · big-4',
      'xai · big-5',
      'xai · big-6',
      'Other (1)',
    ]);
    expect(series[6].data).toEqual([1]);
  });

  it('ranks by summed total across buckets, not the first bucket or appearance', () => {
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [
            { provider_id: 'xai', model_id: 'burst', label: 'burst', value: 100 },
            { provider_id: 'xai', model_id: 'auto', label: 'auto', value: 80 },
            ...['m1', 'm2', 'm3', 'm4', 'm5'].map((model, i) => ({
              provider_id: 'xai',
              model_id: model,
              label: model,
              value: 50 - i * 10,
            })),
          ],
        },
        {
          date: '2026-06-11',
          ts: '2026-06-11T00:00:00Z',
          segments: [
            { provider_id: 'xai', model_id: 'auto', label: 'auto', value: 80 },
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="tokens" />);
    const series = (lastOption as { series: BarSeries }).series;
    // auto totals 160 across both buckets, ahead of burst's single 100.
    expect(series.slice(0, 2).map((s) => s.name)).toEqual(['auto', 'burst']);
    expect(series[6].name).toBe('Other (1)');
    expect(series[6].data).toEqual([10, null]);
  });

  it('lets cache exclusion change which six segments keep a colour', () => {
    const data: HistoryChartResponse = {
      bars: [
        {
          date: '2026-06-10',
          ts: '2026-06-10T00:00:00Z',
          segments: [
            {
              provider_id: 'xai',
              model_id: 'cache-heavy',
              label: 'cache-heavy',
              value: 1000,
              value_cache: 990,
            },
            ...['a', 'b', 'c', 'd', 'e', 'f'].map((model) => ({
              provider_id: 'xai',
              model_id: model,
              label: model,
              value: 100,
            })),
          ],
        },
      ],
    };
    render(<HistoryChart data={data} metric="tokens" excludeCache />);
    const series = (lastOption as { series: BarSeries }).series;
    expect(series.slice(0, 6).map((s) => s.name)).toEqual(['a', 'b', 'c', 'd', 'e', 'f']);
    expect(series[6].name).toBe('Other (1)');
    // cache-heavy's excluded total is 1000 - 990 = 10.
    expect(series[6].data).toEqual([10]);
  });

  it('splits the Other segment back into its models in the tooltip', () => {
    render(<HistoryChart data={barData()} metric="tokens" />);
    const tooltip = (
      lastOption as {
        tooltip: {
          formatter: (
            params: {
              seriesName: string;
              seriesIndex: number;
              value: number;
              dataIndex: number;
            }[],
          ) => string;
        };
      }
    ).tooltip;
    const result = tooltip.formatter([
      { seriesName: 'Other (2)', seriesIndex: 6, value: 30, dataIndex: 0 },
    ]);
    expect(result).toContain(`a: ${formatTokens(10)}`);
    expect(result).toContain(`b: ${formatTokens(20)}`);
  });

  it('caps the percent curves without aggregating them', () => {
    render(<HistoryChart data={percentData(8)} metric="percent" />);
    const series = (lastOption as { series: { name: string }[] }).series;
    expect(series).toHaveLength(6);
    expect(series.map((s) => s.name)).toEqual([
      'series 0',
      'series 1',
      'series 2',
      'series 3',
      'series 4',
      'series 5',
    ]);
  });

  it('says how many series the percent chart left out', () => {
    render(<HistoryChart data={percentData(8)} metric="percent" />);
    expect(screen.getByText('+2 more series not shown')).toBeInTheDocument();
  });

  it('says nothing about missing series when all of them fit', () => {
    render(<HistoryChart data={percentData(6)} metric="percent" />);
    expect(screen.queryByText(/more series not shown/)).not.toBeInTheDocument();
  });
});
