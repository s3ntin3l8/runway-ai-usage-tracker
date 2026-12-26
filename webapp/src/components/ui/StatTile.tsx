// Compact KPI tile: a label over a mono value with an optional dim hint.
// Shared by the History page and the provider-detail KPI strips.

import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';
import type { MonthChange } from '@/lib/monthComparison';
import type { QuotaStatus } from '@/lib/quota';
import { Card } from './Card';
import { MonthChangeLabel } from './MonthChangeLabel';
import { Skeleton } from './Skeleton';

const STATUS_TEXT: Record<QuotaStatus, string> = {
  critical: 'text-critical',
  warning: 'text-warning',
  ok: 'text-fg',
  unlimited: 'text-fg',
  unknown: 'text-fg',
};

export function StatTile({
  label,
  value,
  hint,
  loading,
  error,
  status,
  change,
  className,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  loading?: boolean;
  // When set, the tile's request failed. A failed request is not a zero, so
  // the tile says so instead of rendering a value the user would read as a
  // real measurement.
  error?: string;
  // When set, tints the value by quota severity (critical/warning).
  status?: QuotaStatus;
  // The change since last month. It takes the place beside the value, so the
  // hint moves to the line below, after what the change is measured against.
  change?: MonthChange | null;
  className?: string;
}) {
  return (
    <Card className={cn('px-4 py-3', className)}>
      <p className="text-[11px] font-medium text-fg-subtle">{label}</p>
      {loading ? (
        <Skeleton className="mt-1.5 h-6 w-20" />
      ) : error ? (
        <p className="mt-1 text-[11px] font-medium leading-4 text-critical" role="status">
          {error}
        </p>
      ) : (
        // Wraps instead of squeezing: on a narrow tile the hint drops under the
        // value rather than truncating beside it. The value itself still wraps
        // at its spaces: some are provider-supplied phrases ("No API key
        // configured") that must stay inside the tile, and break-words keeps
        // even one unbroken token (a long id) inside it. A caller whose value must
        // not break (a date) passes it in a whitespace-nowrap span.
        <div className="mt-0.5 flex flex-wrap items-baseline gap-x-2">
          <span
            className={cn(
              'min-w-0 max-w-full break-words font-mono text-lg font-semibold tabular',
              status ? STATUS_TEXT[status] : undefined,
            )}
          >
            {value}
          </span>
          {change ? (
            <MonthChangeLabel change={change} />
          ) : hint ? (
            <span className="min-w-0 truncate text-[11px] text-fg-subtle">{hint}</span>
          ) : null}
        </div>
      )}
      {change && !loading && !error ? (
        <p className="mt-0.5 text-[11px] text-fg-subtle">
          {change.against}
          {hint ? <> · {hint}</> : null}
        </p>
      ) : null}
    </Card>
  );
}
