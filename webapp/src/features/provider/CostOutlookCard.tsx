// Shared "Cost outlook" card: MTD spend → projected EOM gauge + 7-day burn.
// Extracted from ForecastTab so the quota Forecast tab, the spend Forecast tab,
// and the spend Overview hero all share one component.

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Gauge } from '@/components/ui/Gauge';
import { QueryBoundary } from '@/components/ui/QueryBoundary';
import { Skeleton } from '@/components/ui/Skeleton';
import { formatCost } from '@/lib/format';
import { statusForPct } from '@/lib/quota';
import { useProviderCostForecast } from './queries';

const monthPct = (data: { current_month_to_date: number; projected_eom: number }) =>
  data.projected_eom > 0 ? (data.current_month_to_date / data.projected_eom) * 100 : 0;

export function CostOutlookCard({
  providerId,
  accountId,
  className,
}: {
  providerId: string;
  accountId: string;
  className?: string;
}) {
  const cost = useProviderCostForecast(providerId, accountId);

  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Cost outlook</CardTitle>
        {cost.data ? (
          <span className="text-[11px] text-fg-subtle">{cost.data.days_remaining}d left</span>
        ) : null}
      </CardHeader>
      <CardContent>
        <QueryBoundary query={cost} loading={<Skeleton className="h-20 w-full" />}>
          {(data) => (
            <>
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-[13px] text-fg-muted">
                  <strong className="font-mono tabular text-fg">
                    {formatCost(data.current_month_to_date)}
                  </strong>{' '}
                  spent
                </span>
                <span className="text-[13px] text-fg-muted">
                  →{' '}
                  <strong className="font-mono tabular text-fg">
                    {formatCost(data.projected_eom)}
                  </strong>{' '}
                  projected
                </span>
              </div>
              <Gauge
                pct={monthPct(data)}
                status={statusForPct(monthPct(data))}
                className="mt-2"
                label="Month budget used"
              />
              <p className="mt-2 text-[11px] text-fg-subtle">
                {formatCost(data.daily_burn_avg_7d)}/day average over the last 7 days.
              </p>
            </>
          )}
        </QueryBoundary>
      </CardContent>
    </Card>
  );
}
