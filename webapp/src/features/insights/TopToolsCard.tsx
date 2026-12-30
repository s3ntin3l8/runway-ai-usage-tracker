// Top Tools card: most-used tools by invocation count over the selected range.
// Sourced from per-event tool names (Anthropic today), so it reflects Claude
// tool usage — labelled as such to avoid implying every provider contributes.

import type { TopToolEntry } from '@/api/types';
import { RankBar, type RankRow } from '@/components/charts/RankBar';
import { formatAxisNumber, formatCount } from '@/lib/format';
import { formatRangeLabel, type DateRangeValue } from '@/lib/timeRange';
import { INSIGHTS_TOP_N, useTopTools } from './queries';
import { RankingCard } from './RankingCard';
import { rankTitle } from './rankTitle';

function toolRow(t: TopToolEntry): RankRow {
  return { label: t.tool, value: t.calls, sub: `${formatCount(t.msgs)} msgs` };
}

export function TopToolsCard({ range }: { range: DateRangeValue }) {
  const top = useTopTools(range);

  return (
    <RankingCard
      title={`${rankTitle(top.data?.total, top.data?.limit ?? INSIGHTS_TOP_N, 'tools')} · ${formatRangeLabel(range)}`}
      query={top}
      headerAction={<span className="text-[11px] text-fg-subtle">Claude tool use</span>}
      isEmpty={(data) => !data.tools.some((t) => t.calls > 0)}
      emptyText="No tool usage in this range."
    >
      {(data) => (
        <RankBar
          rows={data.tools.map(toolRow)}
          format={(v) => formatCount(v)}
          axisFormat={formatAxisNumber}
        />
      )}
    </RankingCard>
  );
}
