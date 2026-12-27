// Events: the raw per-message event stream for this account, scoped to the
// selected month (defaults to the current month) and paged. Promoted out of the
// Activity tab so the "what did I actually do?" data is a first-class view.

import { useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { QueryBoundary } from '@/components/ui/QueryBoundary';
import { Skeleton } from '@/components/ui/Skeleton';
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/Table';
import { sidecarLabel, useSidecarNames } from '@/features/fleet/queries';
import { formatCost, formatTokens } from '@/lib/format';
import { formatLocalDateTime } from '@/lib/tz';
import { useUsageSource } from '@/hooks/useUsageSource';
import type { TabScope } from './period';
import { useProviderEventsPage } from './queries';

const PAGE_SIZE = 25;

export function EventsTab({
  providerId,
  accountId,
  scope,
  active,
}: {
  providerId: string;
  accountId: string;
  scope: TabScope;
  active: boolean;
}) {
  const [page, setPage] = useState(0);
  const [sidecarId] = useUsageSource();
  const sidecarNames = useSidecarNames();
  // Reset to the first page whenever the account, provider, or selected scope
  // changes — the old offset is meaningless against a different result set.
  const pageScope = JSON.stringify([providerId, accountId, scope.key, sidecarId]);
  const [previousScope, setPreviousScope] = useState(pageScope);
  if (pageScope !== previousScope) {
    setPreviousScope(pageScope);
    setPage(0);
  }
  const q = useProviderEventsPage(providerId, accountId, {
    page,
    pageSize: PAGE_SIZE,
    since: scope.range.since,
    until: scope.range.until,
    enabled: active,
  });

  const scopeLabel = scope.label;
  const total = q.data?.total ?? 0;
  const events = q.data?.events ?? [];
  const start = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const end = Math.min((page + 1) * PAGE_SIZE, total);
  const hasNext = (page + 1) * PAGE_SIZE < total;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Events · {scopeLabel}</CardTitle>
        {q.data ? (
          <span className="text-[11px] text-fg-subtle tabular">
            {total > 0 ? `${start}–${end} of ${total}` : '0'}
          </span>
        ) : null}
      </CardHeader>

      <QueryBoundary
        query={q}
        loading={
          <CardContent>
            <Skeleton className="h-96 w-full" />
          </CardContent>
        }
        isEmpty={() => total === 0}
        empty={
          <CardContent>
            <p className="py-12 text-center text-xs text-fg-subtle">
              No events in {scopeLabel} — per-message events arrive via sidecar ingest.
            </p>
          </CardContent>
        }
      >
        {() => (
          <>
            <Table>
              <THead>
                <TR>
                  <TH>Time</TH>
                  <TH>Model</TH>
                  <TH className="hidden md:table-cell">Sidecar</TH>
                  <TH className="text-right">In</TH>
                  <TH className="text-right">Out</TH>
                  <TH className="hidden text-right sm:table-cell">Cache</TH>
                  <TH className="text-right">Cost</TH>
                </TR>
              </THead>
              <TBody>
                {events.map((e) => (
                  <TR key={e.event_id ?? e.id}>
                    <TD className="font-mono text-xs whitespace-nowrap tabular">
                      {formatLocalDateTime(e.ts, {
                        month: 'short',
                        day: 'numeric',
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </TD>
                    <TD>
                      {e.kind === 'error' ? (
                        <Badge variant="critical">error</Badge>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 text-xs">
                          {e.model_id ?? '—'}
                          {e.effort ? (
                            <Badge variant="neutral" className="uppercase" data-testid="effort-badge">
                              {e.effort}
                            </Badge>
                          ) : null}
                        </span>
                      )}
                    </TD>
                    <TD
                      className="hidden text-xs text-fg-muted md:table-cell"
                      title={e.sidecar_id ?? undefined}
                    >
                      {e.sidecar_id ? sidecarLabel(sidecarNames, e.sidecar_id) : '—'}
                    </TD>
                    <TD className="text-right font-mono text-xs tabular">
                      {formatTokens(e.tokens_input ?? 0)}
                    </TD>
                    <TD className="text-right font-mono text-xs tabular">
                      {formatTokens(e.tokens_output ?? 0)}
                    </TD>
                    <TD className="hidden text-right font-mono text-xs tabular sm:table-cell">
                      {formatTokens((e.tokens_cache_read ?? 0) + (e.tokens_cache_create ?? 0))}
                    </TD>
                    <TD className="text-right font-mono text-xs tabular">{formatCost(e.cost_usd)}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>

            <div className="flex items-center justify-between gap-2 border-t border-edge px-4 py-3">
              <span className="text-[11px] text-fg-subtle tabular">
                Showing {start}–{end} of {total}
              </span>
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={page === 0}
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                  aria-label="Previous page"
                >
                  <ChevronLeft className="size-3.5" aria-hidden /> Prev
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={!hasNext}
                  onClick={() => setPage((p) => p + 1)}
                  aria-label="Next page"
                >
                  Next <ChevronRight className="size-3.5" aria-hidden />
                </Button>
              </div>
            </div>
          </>
        )}
      </QueryBoundary>
    </Card>
  );
}
