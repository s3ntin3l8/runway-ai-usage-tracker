// Top Hosts card: ranks the machines that pushed the events, across every
// provider/account. Answers "which host drove this?" in one glance.
//
// A host is the `sidecar_id` of the events — the hostname that pushed them —
// so the ranking follows the same identity the Fleet page shows. Rows are
// labelled with the Fleet registry's name for that host (custom name, then
// hostname) and fall back to the raw id for a host the server has not
// registered.

import { useState } from 'react';
import type { TopHostEntry } from '@/api/types';
import { RankBar, type RankRow } from '@/components/charts/RankBar';
import { useChartTokens } from '@/components/charts/theme';
import { buildSidecarNameMap, sidecarLabel, useSidecars } from '@/features/fleet/queries';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { formatRangeLabel, type DateRangeValue } from '@/lib/timeRange';
import { INSIGHTS_TOP_N, type TopMetric, useTopHosts } from './queries';
import { RankingCard } from './RankingCard';
import { RANK_AXIS_FORMAT, RANK_FORMAT, TOKENS_COST_OPTIONS } from './rankOptions';
import { rankTitle } from './rankTitle';
import { costSegments, costTotal, hasRankData, tokenSegments, tokenTotal } from './rankSegments';

function hostRow(
  h: TopHostEntry,
  metric: TopMetric,
  excludeCache: boolean,
  series: string[],
  hostNames: Map<string, string>,
): RankRow {
  const sub = [
    `${h.sessions} ${h.sessions === 1 ? 'session' : 'sessions'}`,
    ...(h.providers.length ? [`via ${h.providers.join(', ')}`] : []),
  ].join(' · ');
  const label = sidecarLabel(hostNames, h.sidecar_id);

  if (metric === 'cost') {
    const segments = costSegments(h, series, excludeCache);
    return {
      label,
      // The bar is the sum of the segments it draws, so the bar can never
      // contradict them; the backend's authoritative total is disclosed
      // beside it when the two differ.
      value: segments.reduce((sum, seg) => sum + seg.value, 0),
      reportedValue: costTotal(h, excludeCache),
      sub,
      segments,
    };
  }
  return {
    label,
    value: tokenTotal(h, excludeCache),
    sub,
    segments: tokenSegments(h, series, excludeCache),
  };
}

export function TopHostsCard({ range }: { range: DateRangeValue }) {
  const { excludeCache } = useExcludeCache();
  const t = useChartTokens();
  const [metric, setMetric] = useState<TopMetric>('tokens');
  const top = useTopHosts(metric, range, excludeCache);
  const sidecars = useSidecars();
  const hostNames = buildSidecarNameMap(sidecars.data?.sidecars ?? []);
  const rowsFor = (hosts: TopHostEntry[]) =>
    hosts.map((h) => hostRow(h, metric, excludeCache, t.series, hostNames));

  return (
    <RankingCard
      title={`${rankTitle(top.data?.total, top.data?.limit ?? INSIGHTS_TOP_N, 'hosts')} · ${formatRangeLabel(range)}`}
      query={top}
      control={{
        value: metric,
        onChange: setMetric,
        label: 'Top hosts metric',
        options: TOKENS_COST_OPTIONS,
      }}
      isEmpty={(data) => !hasRankData(rowsFor(data.hosts))}
      emptyText="No host-attributed usage in this range."
    >
      {(data) => (
        <RankBar
          rows={rowsFor(data.hosts)}
          format={RANK_FORMAT[metric]}
          axisFormat={RANK_AXIS_FORMAT[metric]}
        />
      )}
    </RankingCard>
  );
}
