// Insights: cross-provider aggregates — lifetime global stats plus the Top
// Models / Projects / Tools / Sessions / Hosts rankings and the quota rates
// over the shared time range. Unlike History, nothing here keys off a single account.

import { PageHeader, PageHeaderTitle } from '@/components/layout/PageHeader';
import { SidecarFilter } from '@/components/ui/SidecarFilter';
import { ExcludeCacheToggle } from '@/components/ui/ExcludeCacheToggle';
import { TimeRangePicker } from '@/components/ui/TimeRangePicker';
import { useRangeParam } from '@/hooks/useRangeParam';
import { formatRangeLabel } from '@/lib/timeRange';
import { GlobalInsights } from './GlobalInsights';
import { OverallChartCard } from './OverallChartCard';
import { QuotaEconomicsCard } from './QuotaEconomicsCard';
import { TopHostsCard } from './TopHostsCard';
import { TopModelsCard } from './TopModelsCard';
import { TopProjectsCard } from './TopProjectsCard';
import { TopSessionsCard } from './TopSessionsCard';
import { TopToolsCard } from './TopToolsCard';
import { useGlobalStats } from './queries';

export function InsightsPage() {
  // 'period' is the legacy deep-link key. The provider page already
  // accepts it; honouring it here makes the same link work everywhere.
  const [range, setRange] = useRangeParam('period');
  const globalStats = useGlobalStats();

  return (
    <>
      {/*
        Three controls, one of them a wide select: on a phone they do not fit
        beside the title, and the shared header's scrolling action strip hid
        the cache switch off-screen. Below md they wrap onto their own row
        (the provider page header does the same), padded top and bottom; from md
        up it is the one 56px row it always was.
      */}
      <PageHeader className="flex-wrap gap-x-3 gap-y-2 pt-[calc(env(safe-area-inset-top)+0.5rem)] pb-2 md:flex-nowrap md:pt-[env(safe-area-inset-top)] md:pb-0">
        <div className="min-w-0 flex-1">
          <PageHeaderTitle title="Insights" description="Cross-provider usage" />
        </div>
        <div className="flex w-full flex-wrap items-center gap-2 md:w-auto md:flex-nowrap">
          <SidecarFilter />
          <TimeRangePicker value={range} onChange={setRange} />
          <ExcludeCacheToggle />
        </div>
      </PageHeader>
      <div className="flex flex-col gap-4 p-4 lg:p-8">
        {/*
          The range picker in the header applies to everything BELOW this
          block — these are lifetime totals. The scope used to be a trailing
          "· All time" on a heading the size of the other labels, which read
          as if the whole page were scoped one way; it is stated next to the
          numbers and the block is visually separated.
        */}
        <section
          aria-label="All-time totals"
          className="flex flex-col gap-3 rounded-lg border border-edge bg-surface-1 p-4"
        >
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-[13px] font-semibold tracking-tight">Global insights</h2>
            <span className="text-[11px] text-fg-subtle">
              All time — not affected by the range filter
            </span>
          </div>
          <GlobalInsights
            stats={globalStats.data}
            loading={globalStats.isPending}
            error={globalStats.isError ? globalStats.error : null}
            onRetry={() => void globalStats.refetch()}
          />
        </section>

        <div className="flex flex-wrap items-center gap-2 pt-1">
          <h2 className="text-[13px] font-semibold tracking-tight">
            Over time · {formatRangeLabel(range)}
          </h2>
        </div>

        <OverallChartCard range={range} />

        <TopModelsCard range={range} />

        <QuotaEconomicsCard range={range} />

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <TopProjectsCard range={range} />
          <TopToolsCard range={range} />
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <TopSessionsCard range={range} />
          <TopHostsCard range={range} />
        </div>
      </div>
    </>
  );
}
