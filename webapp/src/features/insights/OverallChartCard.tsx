// Overall usage: cross-provider tokens/cost over the selected range, stacked
// per provider. Range-total tiles sit above the chart. Shares the Insights
// page's time range and the global exclude-cache preference.

import { useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { LoadError, QueryBoundary } from '@/components/ui/QueryBoundary';
import { loadFailed } from '@/components/ui/queryState';
import { Skeleton, SkeletonRegion } from '@/components/ui/Skeleton';
import { StatTile } from '@/components/ui/StatTile';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { HistoryChart } from '@/features/history/HistoryChart';
import { useHistoryDeltas } from '@/features/history/queries';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { useUsageSource } from '@/hooks/useUsageSource';
import { formatCost, formatTokens } from '@/lib/format';
import { formatRangeLabel, type DateRangeValue } from '@/lib/timeRange';
import { useOverallChart, type OverallMetric } from './queries';

export function OverallChartCard({ range }: { range: DateRangeValue }) {
  const { excludeCache } = useExcludeCache();
  const [metric, setMetric] = useState<OverallMetric>('tokens');
  const chart = useOverallChart(range, metric);
  const [sidecarId] = useUsageSource();
  const deltas = useHistoryDeltas(range, undefined, undefined, sidecarId);
  const rangeLabel = formatRangeLabel(range);

  const hasData = (chart.data?.bars?.length ?? 0) > 0;

  const rangeTokens =
    (deltas.data?.token_delta_total ?? 0) -
    (excludeCache ? (deltas.data?.token_cache_total ?? 0) : 0);
  const rangeCost =
    (deltas.data?.cost_delta_total ?? 0) -
    (excludeCache ? (deltas.data?.cost_cache_total ?? 0) : 0);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Overall usage · {rangeLabel}</CardTitle>
        <SegmentedControl
          value={metric}
          onChange={(v) => setMetric(v)}
          label="Overall metric"
          options={[
            { value: 'tokens', label: 'Tokens' },
            { value: 'cost', label: 'Cost' },
          ]}
        />
      </CardHeader>
      <CardContent className="flex flex-col gap-3 pt-2">
        {loadFailed(deltas) ? (
          <LoadError queries={[deltas]} title="Could not load the totals" />
        ) : (
          <div className="grid grid-cols-2 gap-3">
            <StatTile
              label={`Tokens (${rangeLabel})`}
              value={formatTokens(rangeTokens)}
              loading={deltas.isPending}
            />
            <StatTile
              label={`Cost (${rangeLabel})`}
              value={formatCost(rangeCost)}
              loading={deltas.isPending}
            />
          </div>
        )}
        <QueryBoundary
          query={chart}
          loading={
            <SkeletonRegion>
              <Skeleton className="h-72 w-full" />
            </SkeletonRegion>
          }
          isEmpty={() => !hasData}
          empty={<p className="py-16 text-center text-xs text-fg-subtle">No usage in this range.</p>}
        >
          {(data) => <HistoryChart data={data} metric={metric} excludeCache={excludeCache} />}
        </QueryBoundary>
      </CardContent>
    </Card>
  );
}
