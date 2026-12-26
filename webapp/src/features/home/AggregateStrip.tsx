// Aggregate strip: this month's cost, its projection, the providers behind it
// and the token/message volume, set against last month where that is fair. The accounts here may mix billing types,
// so the label follows the aggregate: reported money when every account
// reports it, estimated money as soon as one of them does not.

import type { ReactNode } from 'react';
import type { CostForecastResponse, CumulativeResponse } from '@/api/types';
import { Card } from '@/components/ui/Card';
import { MonthChangeLabel } from '@/components/ui/MonthChangeLabel';
import { ProviderGlyph } from '@/components/ui/ProviderGlyph';
import { Skeleton } from '@/components/ui/Skeleton';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { moneyLabel } from '@/lib/billingType';
import { formatCost, formatCount, formatTokens } from '@/lib/format';
import { projectedChange, sameDaysChange, type MonthChange } from '@/lib/monthComparison';
import { utcMonthName } from '@/lib/tz';
import { TILE_GRID } from './layout';

interface AggregateStripProps {
  cost: CostForecastResponse | undefined;
  cumulative: CumulativeResponse | undefined;
  // The billing type of the accounts being aggregated — see
  // `aggregateBillingType` in HomePage.
  billingType: string | null | undefined;
  providerNames: Map<string, string>;
  // Split so the three cost-forecast cards don't wait on the (slower)
  // cumulative token/msg query — they resolve independently.
  costLoading: boolean;
  tokensLoading: boolean;
}

function monthTotals(
  cumulative: CumulativeResponse | undefined,
  excludeCache: boolean,
): {
  tokens: number;
  msgs: number;
} {
  if (!cumulative) return { tokens: 0, msgs: 0 };
  let tokens = 0;
  let msgs = 0;
  for (const entry of cumulative.cumulative) {
    const bucket = entry[cumulative.current_month_key];
    if (!bucket || typeof bucket === 'string') continue;
    const b = bucket;
    tokens +=
      (b.tokens_input ?? 0) +
      (b.tokens_output ?? 0) +
      (excludeCache ? 0 : (b.tokens_cache_read ?? 0) + (b.tokens_cache_create ?? 0)) +
      (b.tokens_reasoning ?? 0);
    msgs += b.msgs ?? 0;
  }
  return { tokens, msgs };
}

const MAX_PROVIDERS = 2;

// Every provider with cost, highest first. Its accounts count as one here: the
// tile answers where the money goes, not which login it went through.
function costByProvider(cost: CostForecastResponse): { id: string; usd: number; share: number }[] {
  const totals = new Map<string, number>();
  for (const { provider_id: id, current_month_to_date: usd } of cost.by_provider) {
    totals.set(id, (totals.get(id) ?? 0) + usd);
  }
  return [...totals]
    .filter(([, usd]) => usd > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([id, usd]) => ({ id, usd, share: (usd / cost.current_month_to_date) * 100 }));
}

export function AggregateStrip({
  cost,
  cumulative,
  billingType,
  providerNames,
  costLoading,
  tokensLoading,
}: AggregateStripProps) {
  const { excludeCache } = useExcludeCache();
  const { tokens, msgs } = monthTotals(cumulative, excludeCache);
  const previous = cost?.previous_month;
  const providers = cost ? costByProvider(cost) : [];
  // The token total follows the user's calendar, the comparison the server's UTC
  // months. Around midnight on the 1st those can be two different months.
  const sameMonth = cost && cumulative?.current_month_key.endsWith(cost.as_of.slice(0, 7));

  return (
    <section aria-label="Monthly aggregates" className={TILE_GRID}>
      <Tile label={`${moneyLabel(billingType)} this month`} loading={costLoading}>
        <Value
          value={formatCost(cost?.current_month_to_date ?? null)}
          change={sameDaysChange(previous, 'cost')}
        />
      </Tile>
      <Tile
        label={cost ? `Projected for ${utcMonthName(cost.as_of, 'long')}` : 'Projected cost'}
        loading={costLoading}
      >
        <Value
          value={formatCost(cost?.projected_eom ?? null)}
          change={cost ? projectedChange(previous, cost.projected_eom) : null}
          hint={cost ? `${cost.days_remaining}d left` : undefined}
        />
      </Tile>
      <Tile
        label={
          providers.length > MAX_PROVIDERS
            ? `Top ${MAX_PROVIDERS} of ${providers.length} providers`
            : 'Cost by provider'
        }
        loading={costLoading}
      >
        {!cost ? (
          <Value value="—" />
        ) : providers.length > 0 ? (
          <ul className="mt-1 flex flex-col gap-1">
            {providers.slice(0, MAX_PROVIDERS).map(({ id, usd, share }) => {
              const name = providerNames.get(id) ?? id;
              return (
                <li key={id} className="flex items-center gap-2 text-xs">
                  <ProviderGlyph providerId={id} name={name} className="size-4 text-[8px]" />
                  <span className="min-w-0 flex-1 truncate">{name}</span>
                  <span
                    aria-hidden
                    className="hidden h-1 w-[14%] shrink-0 overflow-hidden rounded-full bg-surface-3 sm:block"
                  >
                    <span
                      className="block h-full rounded-full bg-fg-subtle"
                      style={{ width: `${share}%` }}
                    />
                  </span>
                  <span className="tabular">{formatCost(usd)}</span>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="mt-1 text-xs text-fg-subtle">No cost this month yet</p>
        )}
      </Tile>
      <Tile label="Tokens this month" loading={tokensLoading}>
        <Value
          value={formatTokens(tokens)}
          change={sameMonth ? sameDaysChange(previous, 'tokens') : null}
          hint={msgs > 0 ? `${formatCount(msgs)} msgs` : undefined}
        />
      </Tile>
    </section>
  );
}

function Tile({
  label,
  loading,
  children,
}: {
  label: string;
  loading: boolean;
  children: ReactNode;
}) {
  return (
    <Card className="px-4 py-3">
      <p className="text-[11px] font-medium text-fg-subtle">{label}</p>
      {loading ? <Skeleton className="mt-1.5 h-6 w-20" /> : children}
    </Card>
  );
}

function Value({
  value,
  change,
  hint,
}: {
  value: string;
  change?: MonthChange | null;
  hint?: string;
}) {
  const below = [change?.against, hint].filter(Boolean).join(' · ');
  return (
    <>
      <p className="mt-0.5 flex flex-wrap items-baseline gap-x-2">
        <span className="font-mono text-lg font-semibold tabular">{value}</span>
        {change ? <MonthChangeLabel change={change} /> : null}
      </p>
      {below ? <p className="mt-0.5 text-[11px] text-fg-subtle">{below}</p> : null}
    </>
  );
}
