// Top Models card: cross-provider model ranking with a tokens/cost toggle.
// Shares the Insights page's time range and the global exclude-cache preference.

import { useState } from 'react';
import { TopModelsBar } from '@/components/charts/TopModelsBar';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { formatRangeLabel, type DateRangeValue } from '@/lib/timeRange';
import { INSIGHTS_TOP_N, useTopModels, type TopMetric } from './queries';
import { RankingCard } from './RankingCard';
import { TOKENS_COST_OPTIONS } from './rankOptions';
import { rankTitle } from './rankTitle';

export function TopModelsCard({ range }: { range: DateRangeValue }) {
  const { excludeCache } = useExcludeCache();
  const [metric, setMetric] = useState<TopMetric>('tokens');
  const top = useTopModels(metric, range, excludeCache);
  const models = top.data?.models ?? [];

  return (
    <RankingCard
      title={`${rankTitle(top.data?.total, top.data?.limit ?? INSIGHTS_TOP_N, 'models')} · ${formatRangeLabel(range)}`}
      query={top}
      control={{
        value: metric,
        onChange: setMetric,
        label: 'Top models metric',
        options: TOKENS_COST_OPTIONS,
      }}
      isEmpty={() => models.length === 0}
      emptyText="No model usage in this range."
    >
      {() => (
        <TopModelsBar models={models} metric={metric} excludeCache={excludeCache} />
      )}
    </RankingCard>
  );
}
