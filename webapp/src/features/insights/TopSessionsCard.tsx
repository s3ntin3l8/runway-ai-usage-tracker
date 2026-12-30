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
import { buildSidecarNameMap, sidecarLabel, useSidecars } from '@/features/fleet/queries';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { formatRangeLabel, type DateRangeValue } from '@/lib/timeRange';
import { INSIGHTS_TOP_N, type TopMetric, useTopSessions } from './queries';
import { RankingCard } from './RankingCard';
import { RANK_AXIS_FORMAT, RANK_FORMAT, TOKENS_COST_OPTIONS } from './rankOptions';
import { rankTitle } from './rankTitle';
import { costSegments, costTotal, hasRankData, tokenSegments, tokenTotal } from './rankSegments';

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

export function TopSessionsCard({ range }: { range: DateRangeValue }) {
  const { excludeCache } = useExcludeCache();
  const t = useChartTokens();
  const [metric, setMetric] = useState<TopMetric>('tokens');
  const top = useTopSessions(metric, range, excludeCache);
  const sidecars = useSidecars();
  const hostNames = buildSidecarNameMap(sidecars.data?.sidecars ?? []);
  const rowsFor = (sessions: TopSessionEntry[]) =>
    sessions.map((s) => sessionRow(s, metric, excludeCache, t.series, hostNames));

  return (
    <RankingCard
      title={`${rankTitle(top.data?.total, top.data?.limit ?? INSIGHTS_TOP_N, 'sessions')} · ${formatRangeLabel(range)}`}
      query={top}
      control={{
        value: metric,
        onChange: setMetric,
        label: 'Top sessions metric',
        options: TOKENS_COST_OPTIONS,
      }}
      isEmpty={(data) => !hasRankData(rowsFor(data.sessions))}
      emptyText="No session-attributed usage in this range."
    >
      {(data) => (
        <RankBar
          rows={rowsFor(data.sessions)}
          format={RANK_FORMAT[metric]}
          axisFormat={RANK_AXIS_FORMAT[metric]}
        />
      )}
    </RankingCard>
  );
}
