import { render } from '@testing-library/react';
import type { HistoryChartResponse } from '@/api/types';
import { HistoryChart } from '@/features/history/HistoryChart';
import { setTzConfig } from '@/lib/tz';
import { zonedTimeAxis } from './timeAxis';

let lastOption: { xAxis: Axis } | null = null;
vi.mock('@/components/charts/EChart', () => ({
  EChart: ({ option }: { option: { xAxis: Axis } }) => {
    lastOption = option;
    return null;
  },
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
    const opts: Intl.DateTimeFormatOptions = {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    };
    expect(label(axis, Date.parse(ts))).toBe(inZone(opts));
    expect(header(axis, Date.parse(ts))).toBe(inZone({ ...opts, year: 'numeric' }));
  });

  it('leaves the axis alone when the configured zone is the system zone', () => {
    setTzConfig({ user_timezone: systemTz });
    const axis = { type: 'time' };
    expect(zonedTimeAxis<{ type: string; axisLabel?: object }>(axis)).toBe(axis);
  });
});
