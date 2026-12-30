// Top Projects card: ranks working directories by tokens, cost, or session
// count. Stacked bars show token/cost breakdown when the metric is tokens or
// cost. Reused globally on Insights and per-provider on the Activity tab.

import { useState } from 'react';
import type { TopProjectEntry } from '@/api/types';
import { RankBar, type RankRow } from '@/components/charts/RankBar';
import { useChartTokens } from '@/components/charts/theme';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { formatAxisNumber, formatCount } from '@/lib/format';
import { formatRangeLabel, type DateRangeValue } from '@/lib/timeRange';
import { INSIGHTS_TOP_N, type ProjectMetric, useTopProjects } from './queries';
import { RankingCard } from './RankingCard';
import { PROJECT_METRIC_OPTIONS, RANK_AXIS_FORMAT, RANK_FORMAT } from './rankOptions';
import { rankTitle } from './rankTitle';
import { costSegments, costTotal, hasRankData, tokenSegments } from './rankSegments';

function projectRow(
  p: TopProjectEntry,
  metric: ProjectMetric,
  excludeCache: boolean,
  series: string[],
): RankRow {
  const sub = p.providers.length ? `via ${p.providers.join(', ')}` : undefined;

  if (metric === 'sessions') {
    return { label: p.project, value: p.sessions, sub };
  }

  if (metric === 'cost') {
    const segments = costSegments(p, series, excludeCache);
    return {
      label: p.project,
      // The bar length is the sum of the segments the bar draws; the
      // backend's authoritative cost total is disclosed beside it when the
      // two disagree (a provider that reports its own cost).
      value: segments.reduce((sum, s) => sum + s.value, 0),
      reportedValue: costTotal(p, excludeCache),
      sub,
      segments,
    };
  }

  // tokens — the backend's token total IS the sum of the components, so
  // there is nothing to disclose beside the drawn total.
  const segments = tokenSegments(p, series, excludeCache);
  return {
    label: p.project,
    value: segments.reduce((sum, s) => sum + s.value, 0),
    sub,
    segments,
  };
}

const FORMAT: Record<ProjectMetric, (v: number) => string> = {
  ...RANK_FORMAT,
  sessions: (v) => formatCount(v),
};

const AXIS_FORMAT: Record<ProjectMetric, (v: number) => string> = {
  ...RANK_AXIS_FORMAT,
  sessions: formatAxisNumber,
};

// The shared range value scopes the ranking; `providerId` narrows it to one
// provider (Activity). `scopeLabel` names the scope in the title — the range's
// own label by default, the provider's scope on the Activity tab.
export function TopProjectsCard({
  range,
  providerId,
  scopeLabel,
}: {
  range: DateRangeValue;
  providerId?: string;
  scopeLabel?: string;
}) {
  const { excludeCache } = useExcludeCache();
  const t = useChartTokens();
  const [metric, setMetric] = useState<ProjectMetric>('tokens');
  const top = useTopProjects(metric, excludeCache, range, providerId);
  const label = scopeLabel ?? formatRangeLabel(range);
  const rowsFor = (projects: TopProjectEntry[]) =>
    projects.map((p) => projectRow(p, metric, excludeCache, t.series));

  return (
    <RankingCard
      title={`${rankTitle(top.data?.total, top.data?.limit ?? INSIGHTS_TOP_N, 'projects')} · ${label}`}
      query={top}
      // Three metric options beside a long title do not fit on a phone:
      // let the control drop under the title instead of clipping.
      headerClassName="flex-wrap"
      control={{
        value: metric,
        onChange: setMetric,
        label: 'Top projects metric',
        options: PROJECT_METRIC_OPTIONS,
      }}
      isEmpty={(data) => !hasRankData(rowsFor(data.projects))}
      emptyText="No project-attributed usage in this range."
    >
      {(data) => (
        <RankBar rows={rowsFor(data.projects)} format={FORMAT[metric]} axisFormat={AXIS_FORMAT[metric]} />
      )}
    </RankingCard>
  );
}
