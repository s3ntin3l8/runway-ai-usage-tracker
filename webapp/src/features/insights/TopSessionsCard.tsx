// Top Sessions card: ranks the sessions behind a usage spike, across every
// provider/account. Answers "which session drove this?" in one glance — the
// per-provider Sessions browser (provider detail → Sessions) stays the
// detailed drill-down.
//
// Each row is labelled by session name, else project (falling back to the tail of the session
// id) and names the host that pushed the session's latest event, so a spike
// can be traced to a machine without leaving the page. A session that moved
// between machines says so.

import { useState } from 'react';
import type { TopSessionEntry } from '@/api/types';
import { RankBar, type RankRow } from '@/components/charts/RankBar';
import { useChartTokens } from '@/components/charts/theme';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { Skeleton, SkeletonRegion } from '@/components/ui/Skeleton';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { buildSidecarNameMap, sidecarLabel, useSidecars } from '@/features/fleet/queries';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { formatAxisCost, formatAxisNumber, formatCost, formatTokens } from '@/lib/format';
import { formatRangeLabel, type DateRangeValue } from '@/lib/timeRange';
import { INSIGHTS_TOP_N, type TopMetric, useTopSessions } from './queries';
import { rankTitle } from './rankTitle';
import { costSegments, costTotal, tokenSegments, tokenTotal } from './rankSegments';
import { CircleAlert } from 'lucide-react';

/** The tail of a session id — enough to recognize one, short enough to label a bar. */
function shortSessionId(sessionId: string): string {
  return sessionId.length > 8 ? sessionId.slice(-8) : sessionId;
}

function sessionRow(
  s: TopSessionEntry,
  metric: TopMetric,
  excludeCache: boolean,
  series: string[],
  hostNames: Map<string, string>,
): RankRow {
  // `sidecar_id` is the host that pushed the session's *latest* event, so it
  // is the host the session ended on. A session that moved between machines
  // says so, rather than pretending it only ever ran on one.
  const host = s.sidecar_id ? sidecarLabel(hostNames, s.sidecar_id) : 'unknown host';
  const sub = [
    shortSessionId(s.session_id),
    host,
    ...(s.hosts > 1 ? [`${s.hosts} hosts`] : []),
    ...(s.providers.length ? [`via ${s.providers.join(', ')}`] : []),
  ].join(' · ');
  const label = s.name || s.project || shortSessionId(s.session_id);

  if (metric === 'cost') {
    const segments = costSegments(s, series, excludeCache);
    return {
      label,
      // The bar is the sum of the segments it draws, so the bar can never
      // contradict them; the backend's authoritative total is disclosed
      // beside it when the two differ.
      value: segments.reduce((sum, seg) => sum + seg.value, 0),
      reportedValue: costTotal(s, excludeCache),
      sub,
      segments,
    };
  }
  return {
    label,
    value: tokenTotal(s, excludeCache),
    sub,
    segments: tokenSegments(s, series, excludeCache),
  };
}

const FORMAT: Record<TopMetric, (v: number) => string> = {
  tokens: (v) => formatTokens(v),
  cost: (v) => formatCost(v),
};

const AXIS_FORMAT: Record<TopMetric, (v: number) => string> = {
  tokens: formatAxisNumber,
  cost: formatAxisCost,
};

export function TopSessionsCard({ range }: { range: DateRangeValue }) {
  const { excludeCache } = useExcludeCache();
  const t = useChartTokens();
  const [metric, setMetric] = useState<TopMetric>('tokens');
  const top = useTopSessions(metric, range, excludeCache);
  const sidecars = useSidecars();
  const hostNames = buildSidecarNameMap(sidecars.data?.sidecars ?? []);
  const rows = (top.data?.sessions ?? []).map((s) =>
    sessionRow(s, metric, excludeCache, t.series, hostNames),
  );
  const hasData = rows.some((r) => r.value > 0);

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {rankTitle(top.data?.total, top.data?.limit ?? INSIGHTS_TOP_N, 'sessions')} ·{' '}
          {formatRangeLabel(range)}
        </CardTitle>
        <SegmentedControl
          value={metric}
          onChange={(v) => setMetric(v as TopMetric)}
          label="Top sessions metric"
          options={[
            { value: 'tokens', label: 'Tokens' },
            { value: 'cost', label: 'Cost' },
          ]}
        />
      </CardHeader>
      <CardContent className="pt-2">
        {top.isPending ? (
          <SkeletonRegion>
            <Skeleton className="h-72 w-full" />
          </SkeletonRegion>
        ) : top.isError ? (
          <EmptyState
            headingLevel="h3"
            icon={CircleAlert}
            title="Could not load this data"
            description={top.error.message}
            action={<Button size="sm" onClick={() => void top.refetch()}>Retry</Button>}
          />
        ) : !hasData ? (
          <p className="py-16 text-center text-xs text-fg-subtle">
            No session-attributed usage in this range.
          </p>
        ) : (
          <RankBar rows={rows} format={FORMAT[metric]} axisFormat={AXIS_FORMAT[metric]} />
        )}
      </CardContent>
    </Card>
  );
}
