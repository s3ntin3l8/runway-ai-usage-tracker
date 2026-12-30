// History: fill curves / token / cost chart for one account, range deltas,
// the window archive (open + closed), and anomaly diagnostics.

import { useMemo, useState } from 'react';
import { CircleAlert } from 'lucide-react';
import type { HistoryChartResponse, HistoryWindowRow } from '@/api/types';
import { PageHeader } from '@/components/layout/PageHeader';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { ExcludeCacheToggle } from '@/components/ui/ExcludeCacheToggle';
import { QueryBoundary } from '@/components/ui/QueryBoundary';
import type { LoadableQuery } from '@/components/ui/queryState';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/Select';
import { Skeleton } from '@/components/ui/Skeleton';
import { StatTile } from '@/components/ui/StatTile';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/Table';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { TimeRangePicker } from '@/components/ui/TimeRangePicker';
import { useAnomalies, useFleet, useProviderConfigs } from '@/features/home/queries';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { useRangeParam } from '@/hooks/useRangeParam';
import { useUsageSource } from '@/hooks/useUsageSource';
import { formatCost, formatPct, formatTokens } from '@/lib/format';
import { errorMessage } from '@/lib/errorMessage';
import { formatRangeLabel, rangeQueryParams } from '@/lib/timeRange';
import { formatLocalDate } from '@/lib/tz';
import { HistoryChart } from './HistoryChart';
import { WindowDetailSheet } from './WindowDetailSheet';
import {
  HISTORY_WINDOWS_PAGE_SIZE,
  useHistoryChart,
  useHistoryDeltas,
  useHistoryWindows,
  type Metric,
} from './queries';
import { labelOrMaskedId } from '@/lib/accountDisplay';

export function HistoryPage() {
  const { excludeCache } = useExcludeCache();
  const fleet = useFleet();
  const providerConfigs = useProviderConfigs();
  const anomalies = useAnomalies();
  // 'period' is the legacy deep-link key. The provider page already
  // accepts it; honouring it here makes the same link work everywhere.
  const [range, setRange] = useRangeParam('period');
  const [metric, setMetric] = useState<Metric>('percent');
  const [accountKey, setAccountKey] = useState<string | null>(null);
  const [detailRow, setDetailRow] = useState<HistoryWindowRow | null>(null);

  const accounts = useMemo(() => {
    const names = new Map(
      (providerConfigs.data?.providers ?? []).map((p) => [p.provider_id, p.name]),
    );
    return (fleet.data?.fleet ?? []).map((e) => ({
      key: `${e.provider_id}:${e.account_id}`,
      providerId: e.provider_id,
      accountId: e.account_id,
      label: `${names.get(e.provider_id) ?? e.provider_id} — ${
        labelOrMaskedId({ account_id: e.account_id, account_label: e.critical_gauge.account_label })
      }`,
    }));
  }, [fleet.data, providerConfigs.data]);

  const matchingAccount = accounts.find((a) => a.key === accountKey);
  const selected = matchingAccount ?? accounts[0] ?? null;

  // An empty fleet may be temporary. Forget the choice once a nonempty
  // account list confirms it is gone.
  if (accountKey !== null && accounts.length > 0 && !matchingAccount) {
    setAccountKey(null);
  }
  const chart = useHistoryChart(
    selected?.providerId ?? null,
    selected?.accountId ?? null,
    range,
    metric,
  );
  const [sidecarId] = useUsageSource();
  const deltas = useHistoryDeltas(range, selected?.providerId, selected?.accountId, sidecarId);
  // Another account or range starts again at the first page.
  const windowsScope = JSON.stringify([selected?.key, rangeQueryParams(range)]);
  const [paging, setPaging] = useState({ scope: windowsScope, page: 1 });
  if (paging.scope !== windowsScope) {
    setPaging({ scope: windowsScope, page: 1 });
  }
  const page = paging.scope === windowsScope ? paging.page : 1;
  const setPage = (next: number) => setPaging({ scope: windowsScope, page: next });
  const windows = useHistoryWindows(
    selected?.providerId ?? null,
    selected?.accountId ?? null,
    range,
    page,
  );
  const windowsTotal = windows.data?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(windowsTotal / HISTORY_WINDOWS_PAGE_SIZE));
  // Windows can age out of a rolling range while a late page is open.
  if (windows.data && !windows.isPlaceholderData && page > pageCount) {
    setPage(pageCount);
  }

  // The fleet settles the account selection; hold the chart skeleton until
  // both are ready so a half-resolved selection never flashes as an empty chart.
  const chartQuery: LoadableQuery<HistoryChartResponse> =
    chart.isPending || fleet.isPending
      ? { data: undefined, error: null, isError: false, refetch: chart.refetch }
      : chart;

  const rangeLabel = formatRangeLabel(range);

  return (
    <>
      <PageHeader
        title="History"
        description="Usage over time"
        actions={
          <>
            <TimeRangePicker value={range} onChange={setRange} />
            <ExcludeCacheToggle compact />
          </>
        }
      />
      <div className="flex flex-col gap-4 p-4 lg:p-8">
        <div className="flex flex-wrap items-center gap-2">
          <Select value={selected?.key ?? ''} onValueChange={setAccountKey}>
            <SelectTrigger className="w-full max-w-72 sm:w-auto" label="Account">
              <SelectValue placeholder="Select account" />
            </SelectTrigger>
            <SelectContent>
              {accounts.map((a) => (
                <SelectItem key={a.key} value={a.key}>
                  {a.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <SegmentedControl
            value={metric}
            onChange={(v) => setMetric(v)}
            label="Chart metric"
            options={[
              { value: 'percent', label: '% used' },
              { value: 'tokens', label: 'Tokens' },
              { value: 'cost', label: 'Cost' },
            ]}
          />
        </div>

        <Card>
          <CardContent className="pt-4">
            <QueryBoundary
              query={chartQuery}
              loading={<Skeleton className="h-72 w-full" />}
              errorFallback="Could not load the usage history"
              isEmpty={(data) =>
                !(
                  (data.series?.some((s) => s.points.length > 0) ?? false) ||
                  (data.bars?.length ?? 0) > 0
                )
              }
              empty={
                <p className="py-16 text-center text-xs text-fg-subtle">
                  No data points in this range.
                </p>
              }
            >
              {(data) => (
                <HistoryChart data={data} metric={metric} excludeCache={excludeCache} />
              )}
            </QueryBoundary>
          </CardContent>
        </Card>

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatTile
            label={`Tokens (${rangeLabel})`}
            value={formatTokens(
              (deltas.data?.token_delta_total ?? 0) -
                (excludeCache ? (deltas.data?.token_cache_total ?? 0) : 0),
            )}
            loading={deltas.isPending}
            error={deltas.isError ? errorMessage(deltas.error, 'Could not load') : undefined}
          />
          <StatTile
            label={`Cost (${rangeLabel})`}
            value={formatCost(
              (deltas.data?.cost_delta_total ?? 0) -
                (excludeCache ? (deltas.data?.cost_cache_total ?? 0) : 0),
            )}
            loading={deltas.isPending}
            error={deltas.isError ? errorMessage(deltas.error, 'Could not load') : undefined}
          />
          <StatTile
            label="Critical series"
            value={String(deltas.data?.critical_series_count ?? 0)}
            loading={deltas.isPending}
            error={deltas.isError ? errorMessage(deltas.error, 'Could not load') : undefined}
          />
          <StatTile
            label="Anomalies today"
            value={String(anomalies.data?.anomalies.length ?? 0)}
            loading={anomalies.isPending}
            error={anomalies.isError ? errorMessage(anomalies.error, 'Could not load') : undefined}
          />
        </div>

        <Card>
          <CardHeader>
            <CardTitle>Quota windows</CardTitle>
            <span className="text-[11px] text-fg-subtle">
              {selected ? selected.label : ''} · {rangeLabel}
            </span>
          </CardHeader>
          {windows.isPending ? (
            <CardContent>
              <Skeleton className="h-32 w-full" />
            </CardContent>
          ) : windows.isError ? (
            <CardContent>
              <EmptyState
                headingLevel="h3"
                icon={CircleAlert}
                title="Could not load the quota windows"
                description={errorMessage(windows.error, 'Could not load the quota windows')}
                action={
                  <Button size="sm" onClick={() => void windows.refetch()}>
                    Retry
                  </Button>
                }
              />
            </CardContent>
          ) : (windows.data?.windows.length ?? 0) === 0 ? (
            <CardContent>
              <p className="py-6 text-center text-xs text-fg-subtle">No windows in this range.</p>
            </CardContent>
          ) : (
            <Table>
              <THead>
                <TR>
                  <TH>Window</TH>
                  <TH>Service</TH>
                  <TH className="hidden sm:table-cell">Type</TH>
                  <TH className="text-right">Peak</TH>
                  <TH className="hidden text-right md:table-cell">Tokens</TH>
                  <TH className="hidden text-right md:table-cell">Cost</TH>
                  <TH className="hidden lg:table-cell">Top model</TH>
                </TR>
              </THead>
              <TBody>
                {windows.data.windows.map((w, i) => (
                  <TR
                    key={`${w.provider_id}-${w.window_start}-${i}`}
                    onClick={() => setDetailRow(w)}
                    className="cursor-pointer hover:bg-surface-2"
                  >
                    <TD className="font-mono text-xs whitespace-nowrap tabular">
                      {/* A <tr> can't take focus, so a click-only row left
                          keyboard and screen-reader users unable to open the
                          window detail at all. The window name holds the real
                          control — a native <button>, so Enter and Space work
                          without hand-rolled key handling. The row keeps its
                          own onClick for mouse users; the button stops the
                          click from bubbling so one click opens one sheet. */}
                      <button
                        type="button"
                        aria-haspopup="dialog"
                        aria-label={`Open details for the ${w.service_name ?? w.provider_id} window`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setDetailRow(w);
                        }}
                        className="cursor-pointer rounded-sm text-left hover:underline focus-visible:underline"
                      >
                        {w.window_start ? (
                          <>
                            {formatLocalDate(w.window_start)} – {formatLocalDate(w.window_end)}
                          </>
                        ) : (
                          '—'
                        )}
                      </button>
                      {w.is_open ? (
                        <Badge variant="accent" className="ml-2">
                          open
                        </Badge>
                      ) : null}
                    </TD>
                    <TD className="text-xs">{w.service_name ?? w.provider_id}</TD>
                    <TD className="hidden text-xs text-fg-muted sm:table-cell">{w.window_type}</TD>
                    <TD className="text-right font-mono tabular">
                      {w.pct_used != null ? formatPct(w.pct_used) : '—'}
                    </TD>
                    <TD className="hidden text-right font-mono tabular md:table-cell">
                      {w.tokens_total != null ? formatTokens(w.tokens_total) : '—'}
                    </TD>
                    <TD className="hidden text-right font-mono tabular md:table-cell">
                      {formatCost(w.cost_usd)}
                    </TD>
                    <TD className="hidden text-xs text-fg-muted lg:table-cell">
                      {w.top_model ?? '—'}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          )}
          {pageCount > 1 && !windows.isError ? (
            <nav
              aria-label="Quota windows pages"
              className="flex flex-wrap items-center justify-between gap-2 border-t border-edge px-4 py-2"
            >
              <span className="text-[11px] text-fg-subtle tabular" aria-live="polite">
                Page {page} of {pageCount} · {windowsTotal} windows
              </span>
              <div className="flex gap-2">
                <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  Newer
                </Button>
                <Button size="sm" disabled={page >= pageCount} onClick={() => setPage(page + 1)}>
                  Older
                </Button>
              </div>
            </nav>
          ) : null}
        </Card>

        {(anomalies.data?.anomalies.length ?? 0) > 0 ? (
          <Card>
            <CardHeader>
              <CardTitle>Anomalies (today vs 30d mean)</CardTitle>
            </CardHeader>
            <Table>
              <THead>
                <TR>
                  <TH>Provider</TH>
                  <TH>Model</TH>
                  <TH className="text-right">Today</TH>
                  <TH className="text-right">30d mean</TH>
                  <TH className="text-right">z-score</TH>
                </TR>
              </THead>
              <TBody>
                {anomalies.data!.anomalies.map((a, i) => (
                  <TR key={`${a.provider_id}-${a.model_id}-${i}`}>
                    <TD className="text-xs">{a.provider_id}</TD>
                    <TD className="text-xs">{a.model_id}</TD>
                    <TD className="text-right font-mono tabular">{formatTokens(a.today_tokens)}</TD>
                    <TD className="text-right font-mono tabular">
                      {formatTokens(a.historical_mean_tokens)}
                    </TD>
                    <TD className="text-right font-mono tabular text-warning">
                      {a.z_score_tokens.toFixed(1)}σ
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </Card>
        ) : null}
      </div>

      <WindowDetailSheet row={detailRow} onClose={() => setDetailRow(null)} />
    </>
  );
}
