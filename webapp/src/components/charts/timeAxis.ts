// ECharts formats a `type: 'time'` axis in the browser's zone and has no option
// for another one. These overrides render its instants in the configured zone.

import { formatLocalDateTime, getUserTz } from '@/lib/tz';

function formatInstant(value: number, opts: Intl.DateTimeFormatOptions): string {
  return formatLocalDateTime(new Date(value).toISOString(), opts);
}

/**
 * A time xAxis in the configured zone. When that is the browser's zone the
 * axis is left alone: ECharts' own level-aware labels are already right there.
 * A tick formatter the caller already set is kept; it must format in the
 * configured zone itself.
 */
export function zonedTimeAxis<A extends { axisLabel?: object }>(axis: A) {
  if (getUserTz() === Intl.DateTimeFormat().resolvedOptions().timeZone) return axis;
  const tick: Intl.DateTimeFormatOptions = {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  };
  const own = (axis.axisLabel as { formatter?: unknown } | undefined)?.formatter;
  return {
    ...axis,
    axisLabel: {
      ...axis.axisLabel,
      hideOverlap: true,
      formatter: own ?? ((value: number) => formatInstant(value, tick)),
    },
    // The axis pointer's label is also the tooltip header.
    axisPointer: {
      label: {
        formatter: ({ value }: { value: number }) =>
          formatInstant(value, { ...tick, year: 'numeric' }),
      },
    },
  };
}
