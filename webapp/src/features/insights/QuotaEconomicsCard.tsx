// Quota economics card: how many tokens one percent of each quota bought, from
// the account's closed windows. Answers "what does my plan really buy, and is
// that shrinking?".

import { CircleAlert } from 'lucide-react';
import type { QuotaEconomicsSeries, QuotaRateSummary } from '@/api/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Skeleton, SkeletonRegion } from '@/components/ui/Skeleton';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { maskAccountId } from '@/lib/accountDisplay';
import { cn } from '@/lib/cn';
import { formatTokens } from '@/lib/format';
import { formatRangeLabel, type DateRangeValue } from '@/lib/timeRange';
import { useQuotaEconomics } from './queries';

/** A change smaller than this is noise, and gets no colour. */
const NOTABLE_CHANGE_PCT = 5;

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function seriesName(s: QuotaEconomicsSeries): string {
  return [
    capitalize(s.provider_id),
    s.window_type.replaceAll('_', ' '),
    s.series_model_id,
    s.series_variant === 'default' ? '' : s.series_variant,
  ]
    .filter(Boolean)
    .join(' · ');
}

const rate = (v: number) => formatTokens(Math.round(v));

function Trend({ values }: { values: number[] }) {
  if (values.length < 2) return <span className="h-6 w-24" aria-hidden />;
  const min = Math.min(...values);
  const span = Math.max(...values) - min;
  const points = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * 96;
      // A flat series sits in the middle rather than on the floor.
      const y = span ? 22 - ((v - min) / span) * 20 : 12;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  return (
    <svg
      viewBox="0 0 96 24"
      className="h-6 w-24 text-accent"
      role="img"
      aria-label={`Tokens per 1% over ${values.length} windows: ${rate(values[0])} first, ${rate(values.at(-1)!)} latest`}
    >
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

function Change({ pct }: { pct: number | null }) {
  if (pct === null) return <span className="text-fg-subtle">—</span>;
  const rounded = Math.round(pct);
  return (
    <span
      className={cn(
        rounded <= -NOTABLE_CHANGE_PCT && 'text-warning',
        rounded >= NOTABLE_CHANGE_PCT && 'text-ok',
      )}
    >
      {rounded > 0 ? '+' : ''}
      {rounded}%
    </span>
  );
}

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] text-fg-subtle">{label}</dt>
      <dd className="font-mono text-[13px] tabular-nums">{children}</dd>
    </div>
  );
}

function SeriesRow({
  series,
  excludeCache,
  minWindows,
}: {
  series: QuotaEconomicsSeries;
  excludeCache: boolean;
  minWindows: number;
}) {
  const summary: QuotaRateSummary = excludeCache ? series.without_cache : series.with_cache;
  const values = series.points.map((p) =>
    excludeCache ? p.tokens_per_pct_no_cache : p.tokens_per_pct,
  );
  return (
    <li className="flex flex-col gap-2 border-t border-edge py-3 first:border-t-0 md:flex-row md:items-center md:gap-4">
      <div className="min-w-0 md:flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-[13px] font-medium">{seriesName(series)}</h3>
          {series.coarse && <Badge variant="warning">Coarse steps</Badge>}
        </div>
        <p className="truncate text-[11px] text-fg-subtle">
          {maskAccountId(series.account_id)} · {series.windows} {series.windows === 1 ? 'window' : 'windows'}
          {summary.session_pct_of_week !== null &&
            ` · one full session uses ${Math.round(summary.session_pct_of_week)}% of the week`}
        </p>
      </div>
      {summary.tokens_per_pct === null || summary.full_window_tokens === null ? (
        <p className="text-[11px] text-fg-subtle">
          Needs {minWindows} windows for a rate; this range has {series.windows}.
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <dl className="grid grid-cols-[6rem_6rem_4rem] gap-3">
            <Stat label="Per 1%">{rate(summary.tokens_per_pct)}</Stat>
            <Stat label="Full window">{rate(summary.full_window_tokens)}</Stat>
            <Stat label="Change">
              <Change pct={summary.change_pct} />
            </Stat>
          </dl>
          <Trend values={values} />
        </div>
      )}
    </li>
  );
}

export function QuotaEconomicsCard({ range }: { range: DateRangeValue }) {
  const { excludeCache } = useExcludeCache();
  const query = useQuotaEconomics(range);
  const series = query.data?.series ?? [];

  return (
    <Card>
      <CardHeader>
        <CardTitle>Tokens per 1% of quota · {formatRangeLabel(range)}</CardTitle>
      </CardHeader>
      <CardContent className="pt-0">
        <p className="text-[11px] text-fg-muted">
          From closed windows, across all hosts. A change can come from the provider or from your
          own model mix: heavier models use a quota faster.
        </p>
        {query.isPending ? (
          <SkeletonRegion>
            <Skeleton className="mt-3 h-40 w-full" />
          </SkeletonRegion>
        ) : query.isError ? (
          <EmptyState
            headingLevel="h3"
            icon={CircleAlert}
            title="Could not load this data"
            description={query.error.message}
            action={<Button size="sm" onClick={() => void query.refetch()}>Retry</Button>}
          />
        ) : series.length === 0 ? (
          <p className="py-16 text-center text-xs text-fg-subtle">
            No closed quota windows with usage in this range.
          </p>
        ) : (
          <ul className="mt-2">
            {series.map((s) => (
              <SeriesRow
                key={[s.provider_id, s.account_id, s.window_type, s.series_model_id, s.series_variant].join('|')}
                series={s}
                excludeCache={excludeCache}
                minWindows={query.data.min_windows}
              />
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
