// Cost: MTD spend + EOM projection for this provider, per-model and
// per-sidecar splits from the cumulative month bucket. The EOM/burn projections
// are forward-looking, so they only apply to the current month — a selected
// past month falls back to that month's recorded spend.

import { useId, useMemo, useState } from 'react';
import { ChevronRight } from 'lucide-react';
import type { CumulativeBucket, CumulativeModelBucket } from '@/api/types';
import { CostDonut, modelCost } from '@/components/charts/CostDonut';
import { buttonVariants } from '@/components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { LoadError, QueryBoundary } from '@/components/ui/QueryBoundary';
import { loadFailed } from '@/components/ui/queryState';
import { Skeleton } from '@/components/ui/Skeleton';
import { StatTile } from '@/components/ui/StatTile';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/Table';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { cn } from '@/lib/cn';
import { moneyLabel as moneyLabelFor } from '@/lib/billingType';
import { relabelSidecarSplit, useSidecarNames } from '@/features/fleet/queries';
import { formatCost, formatTokens } from '@/lib/format';
import { DetailSection, Stat } from './detailPrimitives';
import type { TabScope } from './period';
import { ProviderTrendCard } from './ProviderTrendCard';
import {
  useProviderCostForecast,
  useProviderCumulative,
  useProviderCumulativeMonth,
  useProviderCumulativeRange,
} from './queries';

export function CostTab({
  providerId,
  accountId,
  scope,
  billingType = 'unknown',
}: {
  providerId: string;
  accountId: string;
  scope: TabScope;
  billingType?: 'unknown' | 'subscription' | 'pay_as_you_go';
}) {
  const { excludeCache } = useExcludeCache();
  const range = scope.range;
  // EOM / daily-burn projections are forward-looking, so they only apply to the
  // live calendar month — any other range shows recorded spend for that range.
  const isLiveMonth = scope.isLiveMonth;
  const isRange = !scope.isLiveMonth && !scope.periodKey;
  const cost = useProviderCostForecast(providerId, accountId);
  // `liveCumulative` is always fetched for the scope-independent Lifetime tile
  // (the month/range-scoped responses carry no lifetime bucket).
  const liveCumulative = useProviderCumulative(providerId, accountId);
  const monthCumulative = useProviderCumulativeMonth(
    providerId,
    accountId,
    scope.periodKey ?? '',
    !!scope.periodKey && !scope.isLiveMonth,
  );
  const rangeCumulative = useProviderCumulativeRange(providerId, accountId, range, isRange);
  const cumulative = isLiveMonth
    ? liveCumulative
    : scope.periodKey
      ? monthCumulative
      : rangeCumulative;
  const scopeLabel = scope.label;
  const moneyLabel = moneyLabelFor(billingType);

  const monthBucket = useMemo<CumulativeBucket | null>(() => {
    const data = cumulative.data;
    if (!data) return null;
    const row = data.cumulative.find(
      (c) => c.provider_id === providerId && c.account_id === accountId,
    );
    const bucket = row?.[data.current_month_key];
    return bucket && typeof bucket !== 'string' ? bucket : null;
  }, [cumulative.data, providerId, accountId]);

  // The by-sidecar split is keyed by sidecar id; show the machine names in the donut and table.
  const sidecarNames = useSidecarNames();
  const bySidecar = useMemo(
    () =>
      monthBucket?.by_sidecar
        ? relabelSidecarSplit(monthBucket.by_sidecar, sidecarNames)
        : monthBucket?.by_sidecar,
    [monthBucket, sidecarNames],
  );

  const lifetime = useMemo<CumulativeBucket | null>(() => {
    const row = liveCumulative.data?.cumulative.find(
      (c) => c.provider_id === providerId && c.account_id === accountId,
    );
    return row?.lifetime ?? null;
  }, [liveCumulative.data, providerId, accountId]);

  const recordedCost = (bucket: CumulativeBucket | null): number | null =>
    bucket?.cost_usd == null
      ? null
      : Math.max(
          0,
          bucket.cost_usd -
            (excludeCache
              ? bucket.cost_cache ?? (bucket.cost_cache_read ?? 0) + (bucket.cost_cache_create ?? 0)
              : 0),
        );

  const stats = isLiveMonth
    ? [
        {
          label: `${moneyLabel} (MTD)`,
          value: formatCost(cost.data?.current_month_to_date ?? null),
        },
        {
          label: 'Projected cost (EOM)',
          value: formatCost(cost.data?.projected_eom ?? null),
          hint: cost.data ? `${cost.data.days_remaining}d left` : undefined,
        },
        {
          label: `${moneyLabel} per day (7d)`,
          value: formatCost(cost.data?.daily_burn_avg_7d ?? null),
        },
          { label: `${moneyLabel} (lifetime)`, value: formatCost(recordedCost(lifetime)) },
      ]
    : [
        { label: `${moneyLabel} · ${scopeLabel}`, value: formatCost(recordedCost(monthBucket)) },
        {
          label: 'Projected cost (EOM)',
          value: '—',
          hint: 'current month only',
        },
        {
          label: `${moneyLabel} per day (7d)`,
          value: '—',
          hint: 'current month only',
        },
        { label: `${moneyLabel} (lifetime)`, value: formatCost(recordedCost(lifetime)) },
      ];
  const statsLoading = isLiveMonth
    ? cost.isPending || cumulative.isPending
    : cumulative.isPending || liveCumulative.isPending;

  const statsQueries = isLiveMonth ? [cost, cumulative] : [cumulative, liveCumulative];

  return (
    <div className="flex flex-col gap-4">
      {statsQueries.some(loadFailed) ? (
        <Card>
          <LoadError queries={statsQueries} title="Could not load the totals" />
        </Card>
      ) : (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {stats.map((stat) => (
            <StatTile
              key={stat.label}
              label={stat.label}
              value={stat.value}
              hint={stat.hint}
              loading={statsLoading}
            />
          ))}
        </div>
      )}

      <ProviderTrendCard
        providerId={providerId}
        accountId={accountId}
        metric="cost"
        title={`${moneyLabel} per day · ${scopeLabel}`}
        range={range}
        excludeCache={excludeCache}
      />

      <SplitTable
        title={`${moneyLabel} by model · ${scopeLabel}`}
        split={monthBucket?.by_model}
        query={cumulative}
        nameHeader="Model"
        scopeLabel={scopeLabel}
        valueLabel={moneyLabel}
      />
      <SplitTable
        title={`${moneyLabel} by sidecar · ${scopeLabel}`}
        split={bySidecar}
        query={cumulative}
        nameHeader="Sidecar"
        scopeLabel={scopeLabel}
        valueLabel={moneyLabel}
      />
    </div>
  );
}

function SplitTable({
  title,
  split,
  query,
  nameHeader,
  scopeLabel,
  valueLabel,
}: {
  title: string;
  split: CumulativeBucket['by_model'] | undefined | null;
  query: ReturnType<typeof useProviderCumulative>;
  nameHeader: string;
  scopeLabel: string;
  valueLabel: string;
}) {
  const { excludeCache } = useExcludeCache();
  const rows = Object.entries(split ?? {}).sort(
    ([, a], [, b]) => modelCost(b, excludeCache) - modelCost(a, excludeCache),
  );
  // Reasoning is rarely populated — only show its column when some row has it.
  const hasReasoning = rows.some(([, b]) => (b.tokens_reasoning ?? 0) > 0);
  // colSpan for the expandable detail row: chevron + name + messages + input +
  // output + cost (6), plus cache read/write (2) and reasoning (1) when shown.
  const colSpan = 6 + (excludeCache ? 0 : 2) + (hasReasoning ? 1 : 0);
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <QueryBoundary
        query={query}
        loading={
          <CardContent>
            <Skeleton className="h-24 w-full" />
          </CardContent>
        }
        isEmpty={() => rows.length === 0}
        empty={
          <CardContent>
            <p className="py-4 text-center text-xs text-fg-subtle">No cost data in {scopeLabel}.</p>
          </CardContent>
        }
      >
        {() => (
          <>
            <CardContent>
              <CostDonut data={split ?? {}} className="h-44" excludeCache={excludeCache} />
            </CardContent>
            <div className="overflow-x-auto">
              <Table>
                <THead>
                  <TR>
                    <TH className="w-8">
                      {/* The chevron column carries no data, but an unnamed
                          column header is still a header — name it for what it
                          does. */}
                      <span className="sr-only">Details</span>
                    </TH>
                    <TH>{nameHeader}</TH>
                    <TH className="text-right">Messages</TH>
                    <TH className="text-right">Input</TH>
                    <TH className="text-right">Output</TH>
                    {excludeCache ? null : (
                      <>
                        <TH className="text-right">Cache read</TH>
                        <TH className="text-right">Cache write</TH>
                      </>
                    )}
                    {hasReasoning ? <TH className="text-right">Reasoning</TH> : null}
                    <TH className="text-right">{valueLabel}</TH>
                  </TR>
                </THead>
                <TBody>
                  {rows.map(([name, b]) => (
                    <SplitRow
                      key={name}
                      name={name}
                      b={b}
                      excludeCache={excludeCache}
                      hasReasoning={hasReasoning}
                      colSpan={colSpan}
                      valueLabel={valueLabel}
                    />
                  ))}
                </TBody>
              </Table>
            </div>
          </>
        )}
      </QueryBoundary>
    </Card>
  );
}

// One model/sidecar row. Collapsed it mirrors the token columns; expanding it
// reveals the cost split per token category (reasoning folds into Output, billed
// at the output rate). Cache cost cells drop out under the exclude-cache toggle,
// matching the collapsed token columns and the Cost total.
function SplitRow({
  name,
  b,
  excludeCache,
  hasReasoning,
  colSpan,
  valueLabel,
}: {
  name: string;
  b: CumulativeModelBucket;
  excludeCache: boolean;
  hasReasoning: boolean;
  colSpan: number;
  valueLabel: string;
}) {
  const [open, setOpen] = useState(false);
  // The expand control owns the open state, so the state lives on the button
  // (aria-expanded) and points at the detail row it reveals.
  const detailId = useId();
  return (
    <>
      <TR
        className="cursor-pointer hover:bg-surface-2/50"
        onClick={() => setOpen((v) => !v)}
      >
        <TD className="w-8 pr-0 text-fg-subtle">
          {/* A <tr> can't take focus, so a click-only row left keyboard and
              screen-reader users unable to open the breakdown at all. The
              chevron therefore holds the real control — a native <button>, so
              Enter and Space work without hand-rolled key handling. The row
              keeps its own onClick for mouse users; the button stops the click
              from bubbling so one click still toggles exactly once. */}
          <button
            type="button"
            aria-expanded={open}
            aria-label={`${open ? 'Collapse' : 'Expand'} ${valueLabel} breakdown for ${name}`}
            aria-controls={open ? detailId : undefined}
            onClick={(e) => {
              e.stopPropagation();
              setOpen((v) => !v);
            }}
            className={cn(
              buttonVariants({ variant: 'ghost', size: 'icon-sm' }),
              // The 32px icon target overhangs the cell padding on both sides,
              // so the chevron column keeps its original width and the icon
              // stays exactly where it was.
              '-ml-2 -mr-2 text-fg-subtle hover:bg-transparent',
            )}
          >
            <ChevronRight
              className={cn('size-4 transition-transform duration-150', open && 'rotate-90')}
              aria-hidden
            />
          </button>
        </TD>
        <TD className="font-medium">{name}</TD>
        <TD className="text-right font-mono tabular">{b.msgs ?? 0}</TD>
        <TD className="text-right font-mono tabular">{formatTokens(b.tokens_input ?? 0)}</TD>
        <TD className="text-right font-mono tabular">{formatTokens(b.tokens_output ?? 0)}</TD>
        {excludeCache ? null : (
          <>
            <TD className="text-right font-mono tabular">
              {formatTokens(b.tokens_cache_read ?? 0)}
            </TD>
            <TD className="text-right font-mono tabular">
              {formatTokens(b.tokens_cache_create ?? 0)}
            </TD>
          </>
        )}
        {hasReasoning ? (
          <TD className="text-right font-mono tabular">
            {formatTokens(b.tokens_reasoning ?? 0)}
          </TD>
        ) : null}
        <TD className="text-right font-mono tabular">{formatCost(modelCost(b, excludeCache))}</TD>
      </TR>
      {open ? (
        <TR className="hover:bg-transparent">
          <TD id={detailId} colSpan={colSpan} className="p-0">
            <div className="bg-surface-2/40 px-4 py-4">
              <DetailSection title={`${valueLabel} breakdown`}>
                <div className="grid grid-cols-3 gap-3 sm:grid-cols-5">
                  <Stat label="Input $" value={formatCost(b.cost_input ?? 0)} />
                  <Stat label="Output $" value={formatCost(b.cost_output ?? 0)} />
                  {excludeCache ? null : (
                    <>
                      <Stat label="Cache read $" value={formatCost(b.cost_cache_read ?? 0)} />
                      <Stat label="Cache write $" value={formatCost(b.cost_cache_create ?? 0)} />
                    </>
                  )}
                  <Stat label="Total $" value={formatCost(modelCost(b, excludeCache))} />
                </div>
              </DetailSection>
            </div>
          </TD>
        </TR>
      ) : null}
    </>
  );
}
