// Cost distribution donut: one slice per key (model_id or sidecar) in a
// period bucket's by_model / by_sidecar map, sized by that entry's cost in USD.

import { useMemo, useState } from 'react';
import { format } from 'echarts/core';
import type { CumulativeModelBucket } from '@/api/types';
import { bucketCost } from '@/lib/cost';
import { formatCost } from '@/lib/format';
import { EChart } from './EChart';
import { AccessibleSummary } from './accessibleSummary';
import { baseTooltip, capChartSlices, otherSeriesLabel, useChartTokens } from './theme';

export function CostDonut({
  data,
  className,
  excludeCache = false,
}: {
  data: Record<string, CumulativeModelBucket>;
  className?: string;
  excludeCache?: boolean;
}) {
  const t = useChartTokens();
  // Track legend deselection so the center total reflects only visible slices.
  const [selected, setSelected] = useState<Record<string, boolean>>({});
  // Built once and shared by the chart and its text alternative.
  const slices = useMemo(
    () =>
      Object.entries(data)
        .map(([name, b]) => ({ name, value: bucketCost(b, excludeCache) }))
        .filter((d) => d.value > 0)
        .sort((a, b) => b.value - a.value),
    [data, excludeCache],
  );
  // The palette has six colours: the entries past the sixth share one
  // "Other (N)" slice instead of repeating a colour. The slice values still
  // add up to every entry's cost, so the total in the middle stays the true
  // one.
  const capped = useMemo(() => capChartSlices(slices), [slices]);
  const otherName = capped.hiddenCount > 0 ? otherSeriesLabel(capped.hiddenCount) : null;
  const option = useMemo(() => {
    const total = capped.slices
      .filter((d) => selected[d.name] !== false)
      .reduce((sum, d) => sum + d.value, 0);
    return {
      // The last colour is the grey the "Other" slice takes; the six
      // categorical colours ahead of it belong to the drawn entries.
      color: [...t.series, t.fgMuted],
      tooltip: {
        ...baseTooltip(t),
        formatter: (p: { name: string; value: number; percent: number; dataIndex?: number }) => {
          const head = `${format.encodeHTML(p.name)}: ${formatCost(p.value)} (${p.percent}%)`;
          if (!otherName || p.dataIndex !== capped.slices.length - 1) return head;
          return [
            head,
            ...capped.hidden.map(
              (h) =>
                `<span style="opacity:.65">${format.encodeHTML(h.name)}: ${formatCost(h.value)}</span>`,
            ),
          ].join('<br/>');
        },
      },
      legend: {
        bottom: 0,
        icon: 'circle',
        itemWidth: 8,
        itemHeight: 8,
        textStyle: { color: t.fgMuted, fontSize: 11, fontFamily: t.fontFamily },
        selected,
      },
      series: [
        {
          type: 'pie',
          radius: ['58%', '78%'],
          center: ['50%', '42%'],
          avoidLabelOverlap: true,
          itemStyle: { borderColor: t.surface, borderWidth: 2 },
          label: {
            show: true,
            position: 'center',
            formatter: () => formatCost(total),
            color: t.fg,
            fontSize: 18,
            fontWeight: 600,
            fontFamily: t.monoFamily,
          },
          emphasis: { label: { show: true } },
          data: capped.slices,
        },
      ],
    };
  }, [capped, t, selected, otherName]);

  return (
    <>
      <EChart
        option={option}
        className={className ?? 'h-56'}
        ariaLabel="Cost by model chart"
        onReady={(chart) =>
          chart.on('legendselectchanged', (e) =>
            setSelected((e as { selected: Record<string, boolean> }).selected),
          )
        }
      />
      {/* The legend names the entries, but each cost exists only in the
          canvas and the hover tooltip. The summary lists the slices the
          chart draws, so it cannot claim more entries than the chart shows. */}
      <AccessibleSummary
        caption="Cost by model"
        entries={capped.slices.map((s) => ({
          label: s.name,
          value: formatCost(s.value),
          details:
            otherName === s.name
              ? capped.hidden.map((h) => ({ label: h.name, value: formatCost(h.value) }))
              : undefined,
        }))}
      />
    </>
  );
}
