import { render } from '@testing-library/react';
import type { ForecastEntry, HistoryChartResponse, HistoryWindowRow } from '@/api/types';
import { TrajectoryChart } from '@/components/charts/TrajectoryChart';
import { HistoryChart } from '@/features/history/HistoryChart';
import { WindowDetailSheet } from '@/features/history/WindowDetailSheet';
import { setTzConfig } from '@/lib/tz';
import { zonedTimeAxis } from './timeAxis';

let lastOption: { xAxis: Axis } | null = null;
vi.mock('@/components/charts/EChart', () => ({
  EChart: ({ option }: { option: { xAxis: Axis } }) => {
    lastOption = option;
    return null;
  },
}));

vi.mock('@/features/history/queries', () => ({
  useWindowDetail: () => ({
    data: { fill_series: [{ ts: '2026-12-09T23:00:00+00:00', pct_used: 30 }], fill_by_model: [] },
    isPending: false,
    isError: false,
  }),
}));

vi.mock('@/components/charts/theme', async () => ({
  ...(await vi.importActual<object>('@/components/charts/theme')),
  useChartTokens: () => ({ series: ['#a'] }),
  baseTooltip: () => ({}),
  baseAxisStyle: () => ({}),
}));

interface Axis {
  axisLabel: { formatter?: (value: never) => string };
  axisPointer?: { label: { formatter: (params: { value: never }) => string } };
}

const systemTz = Intl.DateTimeFormat().resolvedOptions().timeZone;
// A zone whose offset differs from the system's, whatever that is.
const otherTz = systemTz === 'Asia/Kolkata' ? 'America/New_York' : 'Asia/Kolkata';
const ts = '2026-12-09T23:00:00+00:00';

const label = (axis: Axis, value: string | number) => axis.axisLabel.formatter!(value as never);
const header = (axis: Axis, value: string | number) =>
  axis.axisPointer!.label.formatter({ value: value as never });
const inZone = (opts: Intl.DateTimeFormatOptions) =>
  new Date(ts).toLocaleString([], { timeZone: otherTz, ...opts });

describe('chart time axes with a configured timezone', () => {
  beforeEach(() => setTzConfig({ user_timezone: otherTz }));
  afterEach(() => setTzConfig({ user_timezone: null }));

  it('formats the bar chart tooltip header like its axis label', () => {
    const data: HistoryChartResponse = { bars: [{ date: '2026-12-09', ts, segments: [] }] };
    render(<HistoryChart data={data} metric="tokens" />);
    const axis = lastOption!.xAxis;
    expect(header(axis, ts)).toBe(label(axis, ts));
    expect(header(axis, ts)).toBe(inZone({ month: 'short', day: 'numeric', hour: '2-digit' }));
  });

  it('shows time axis labels and headers in the configured zone', () => {
    render(<HistoryChart data={{ series: [] }} metric="percent" />);
    const axis = lastOption!.xAxis;
    expect(label(axis, Date.parse(ts))).toBe(inZone(tickOpts));
    expect(header(axis, Date.parse(ts))).toBe(inZone({ ...tickOpts, year: 'numeric' }));
  });

  const tickOpts: Intl.DateTimeFormatOptions = {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  };

  it('shows the window detail axis in the configured zone', () => {
    const row: HistoryWindowRow = {
      provider_id: 'claude',
      account_id: 'default',
      window_type: 'weekly',
      window_start: '2026-12-07T00:00:00+00:00',
      window_end: '2026-12-14T00:00:00+00:00',
    };
    render(<WindowDetailSheet row={row} onClose={() => {}} />);
    const axis = lastOption!.xAxis;
    expect(label(axis, Date.parse(ts))).toBe(inZone(tickOpts));
    expect(header(axis, Date.parse(ts))).toBe(inZone({ ...tickOpts, year: 'numeric' }));
  });

  it('keeps the trajectory weekday labels and shows its header in the configured zone', () => {
    const forecast: ForecastEntry = {
      provider_id: 'claude',
      account_id: 'default',
      status: 'ok',
      series: [{ ts, pct: 30 }],
    };
    render(<TrajectoryChart forecast={forecast} />);
    const axis = lastOption!.xAxis;
    expect(label(axis, Date.parse(ts))).toBe(
      inZone({ weekday: 'short', hour: '2-digit', minute: '2-digit' }),
    );
    expect(header(axis, Date.parse(ts))).toBe(inZone({ ...tickOpts, year: 'numeric' }));
  });

  it('leaves the axis alone when the configured zone is the system zone', () => {
    setTzConfig({ user_timezone: systemTz });
    const axis = { type: 'time' };
    expect(zonedTimeAxis<{ type: string; axisLabel?: object }>(axis)).toBe(axis);
  });
});
