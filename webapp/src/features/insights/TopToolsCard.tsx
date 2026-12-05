// Top Tools card: most-used tools by invocation count over the selected range.
// Sourced from per-event tool names (Anthropic today), so it reflects Claude
// tool usage — labelled as such to avoid implying every provider contributes.

import type { TopToolEntry } from '@/api/types';
import { RankBar, type RankRow } from '@/components/charts/RankBar';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { Skeleton, SkeletonRegion } from '@/components/ui/Skeleton';
import { formatAxisNumber, formatCount } from '@/lib/format';
import { formatRangeLabel, type DateRangeValue } from '@/lib/timeRange';
import { INSIGHTS_TOP_N, useTopTools } from './queries';
import { rankTitle } from './rankTitle';
import { CircleAlert } from 'lucide-react';

function toolRow(t: TopToolEntry): RankRow {
  return { label: t.tool, value: t.calls, sub: `${formatCount(t.msgs)} msgs` };
}

export function TopToolsCard({ range }: { range: DateRangeValue }) {
  const top = useTopTools(range);
  const rows = (top.data?.tools ?? []).map(toolRow);
  const hasData = rows.some((r) => r.value > 0);

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {rankTitle(top.data?.total, top.data?.limit ?? INSIGHTS_TOP_N, 'tools')} ·{' '}
          {formatRangeLabel(range)}
        </CardTitle>
        <span className="text-[11px] text-fg-subtle">Claude tool use</span>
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
          <p className="py-16 text-center text-xs text-fg-subtle">No tool usage in this range.</p>
        ) : (
          <RankBar rows={rows} format={(v) => formatCount(v)} axisFormat={formatAxisNumber} />
        )}
      </CardContent>
    </Card>
  );
}
