// Activity: "what have I been doing?" — per-day token volume, the token
// composition this month, the hour×weekday heatmap and top sessions (with
// subagent splits). The raw per-message event tail lives in the Events tab.

import { useMemo } from 'react';
import type { CumulativeBucket } from '@/api/types';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { QueryBoundary } from '@/components/ui/QueryBoundary';
import { Skeleton } from '@/components/ui/Skeleton';
import { ModelDonut } from '@/components/charts/ModelDonut';
import { TokenDonut } from '@/components/charts/TokenDonut';
import { UsageHeatmap } from '@/components/charts/UsageHeatmap';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { hasTokenData } from '@/lib/cumulative';
import { getUserTz } from '@/lib/tz';
import { TopProjectsCard } from '@/features/insights/TopProjectsCard';
import { rankTitle } from '@/features/insights/rankTitle';
import type { TabScope } from './period';
import { ProviderTrendCard } from './ProviderTrendCard';
import { SessionsTable } from './SessionsTable';
import {
  ACTIVITY_TOP_SESSIONS_N,
  useProviderCumulative,
  useProviderCumulativeMonth,
  useProviderCumulativeRange,
  useProviderHeatmap,
  useProviderSessions,
} from './queries';

export function ActivityTab({
  providerId,
  accountId,
  scope,
}: {
  providerId: string;
  accountId: string;
  scope: TabScope;
}) {
  const { excludeCache } = useExcludeCache();
  // Every panel honours the one selected range — a rolling window, the live
  // calendar month, a past month, or a custom span — see issue #87.
  const range = scope.range;
  const heatmap = useProviderHeatmap(providerId, accountId, getUserTz(), range);
  const sessions = useProviderSessions(providerId, accountId, range);
  // The live, month-scoped and range-scoped cumulative responses all set
  // `current_month_key` to the bucket that holds the data, so the read below is
  // source-agnostic. Pick the source matching the active scope; the other hooks
  // stay disabled.
  const isRange = !scope.isLiveMonth && !scope.periodKey;
  const liveCumulative = useProviderCumulative(providerId, accountId);
  const monthCumulative = useProviderCumulativeMonth(
    providerId,
    accountId,
    scope.periodKey ?? '',
    !!scope.periodKey && !scope.isLiveMonth,
  );
  const rangeCumulative = useProviderCumulativeRange(providerId, accountId, range, isRange);
  const cumulative = scope.isLiveMonth
    ? liveCumulative
    : scope.periodKey
      ? monthCumulative
      : rangeCumulative;
  const scopeLabel = scope.label;

  const monthBucket = useMemo<CumulativeBucket | null>(() => {
    const data = cumulative.data;
    if (!data) return null;
    const row = data.cumulative.find(
      (c) => c.provider_id === providerId && c.account_id === accountId,
    );
    const bucket = row?.[data.current_month_key];
    return bucket && typeof bucket !== 'string' ? bucket : null;
  }, [cumulative.data, providerId, accountId]);

  return (
    <div className="flex flex-col gap-4">
      <ProviderTrendCard
        providerId={providerId}
        accountId={accountId}
        metric="tokens"
        title={`Tokens per day · ${scopeLabel}`}
        range={range}
        excludeCache={excludeCache}
      />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Token composition · {scopeLabel}</CardTitle>
          </CardHeader>
          <CardContent>
            <QueryBoundary
              query={cumulative}
              loading={<Skeleton className="h-56 w-full" />}
              isEmpty={() => !hasTokenData(monthBucket, excludeCache)}
              empty={
                <p className="py-8 text-center text-xs text-fg-subtle">
                  No usage recorded in {scopeLabel}.
                </p>
              }
            >
              {() => <TokenDonut bucket={monthBucket!} excludeCache={excludeCache} />}
            </QueryBoundary>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Tokens by model · {scopeLabel}</CardTitle>
          </CardHeader>
          <CardContent>
            <QueryBoundary
              query={cumulative}
              loading={<Skeleton className="h-56 w-full" />}
              isEmpty={() => Object.keys(monthBucket?.by_model ?? {}).length === 0}
              empty={
                <p className="py-8 text-center text-xs text-fg-subtle">
                  No per-model usage in {scopeLabel}.
                </p>
              }
            >
              {() => <ModelDonut byModel={monthBucket!.by_model!} excludeCache={excludeCache} />}
            </QueryBoundary>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{`Activity by hour · ${scopeLabel}`}</CardTitle>
          {heatmap.data ? (
            <span className="text-[11px] text-fg-subtle">{heatmap.data.tz}</span>
          ) : null}
        </CardHeader>
        <CardContent>
          <QueryBoundary
            query={heatmap}
            loading={<Skeleton className="h-56 w-full" />}
            isEmpty={(data) => !data.cells.some((c) => c.tokens > 0)}
            empty={
              <p className="py-8 text-center text-xs text-fg-subtle">
                {`No event activity in ${scopeLabel}.`}
              </p>
            }
          >
            {(data) => <UsageHeatmap cells={data.cells} />}
          </QueryBoundary>
        </CardContent>
      </Card>

      <TopProjectsCard
        range={scope.value}
        providerId={providerId}
        scopeLabel={scopeLabel}
      />

      <Card>
        <CardHeader>
          <CardTitle>
            {/* The provider's own session list is capped too, so its title
                states the cap. It comes from `/usage/sessions`, which reports
                no untruncated total, so the cap is all that can be said —
                and when fewer sessions came back than the cap, the title
                states how many there were. */}
            {rankTitle(
              sessions.data && sessions.data.sessions.length < ACTIVITY_TOP_SESSIONS_N
                ? sessions.data.sessions.length
                : undefined,
              ACTIVITY_TOP_SESSIONS_N,
              'sessions',
            )}{' '}
            · {scopeLabel}
          </CardTitle>
        </CardHeader>
        <QueryBoundary
          query={sessions}
          loading={
            <CardContent>
              <Skeleton className="h-24 w-full" />
            </CardContent>
          }
          isEmpty={(data) => data.sessions.length === 0}
          empty={
            <CardContent>
              <p className="py-4 text-center text-xs text-fg-subtle">
                No sessions recorded — session data needs a sidecar feeding events.
              </p>
            </CardContent>
          }
        >
          {(data) => <SessionsTable sessions={data.sessions} excludeCache={excludeCache} />}
        </QueryBoundary>
      </Card>
    </div>
  );
}
