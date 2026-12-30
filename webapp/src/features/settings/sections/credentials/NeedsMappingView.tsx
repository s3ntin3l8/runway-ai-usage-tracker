// Credentials a machine reported that no account is known for, plus collected usage that
// couldn't be filed under an account. Both end the same way: pick the account.

import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { CircleCheck } from 'lucide-react';
import { fetchUntaggedCredentials } from '@/api/endpoints';
import type { UntaggedCredential } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { QueryBoundary } from '@/components/ui/QueryBoundary';
import { Skeleton } from '@/components/ui/Skeleton';
import { PendingUsageEventsCard } from '@/features/fleet/PendingUsageEventsCard';
import {
  UntaggedCredentialsDialog,
  displayOrigin,
  sourceDescription,
  sourceLabel,
} from '@/features/fleet/UntaggedCredentialsDialog';
import { buildSidecarNameMap, sidecarLabel, useSidecars } from '@/features/fleet/queries';
import { timeAgo } from '@/lib/format';
import { queryKeys } from '@/lib/queryKeys';

export function NeedsMappingView({ pendingUsageEvents }: { pendingUsageEvents: number }) {
  const untagged = useQuery({
    queryKey: queryKeys.fleet.untaggedCredentials('all'),
    queryFn: () => fetchUntaggedCredentials(),
  });
  const sidecars = useSidecars();
  const names = buildSidecarNameMap(sidecars.data?.sidecars ?? []);
  const [resolving, setResolving] = useState<UntaggedCredential | 'all' | null>(null);

  const items = untagged.data?.items ?? [];

  // A deep link (the Home "credential unmapped" banner) names one origin on one machine:
  // open its assignment dialog once, then drop the params so closing it stays closed.
  const [params, setParams] = useSearchParams();
  const wanted = {
    sidecar: params.get('sidecar'),
    provider: params.get('provider'),
    origin: params.get('origin'),
  };
  useEffect(() => {
    if (!wanted.sidecar || !wanted.provider || !wanted.origin || untagged.isPending) return;
    const match = items.find(
      (i) =>
        i.sidecar_id === wanted.sidecar &&
        i.provider_id === wanted.provider &&
        i.credential_origin.split('#')[0] === wanted.origin,
    );
    // A cached list can predate the credential: keep the link until fresh data says it is
    // really gone.
    if (!match && (untagged.isFetching || !untagged.isSuccess)) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- Consume the router deep link in the same effect that opens its dialog.
    if (match) setResolving(match);
    const copy = new URLSearchParams(params);
    ['sidecar', 'provider', 'origin'].forEach((key) => copy.delete(key));
    setParams(copy, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [untagged.isPending, untagged.isFetching, wanted.sidecar, wanted.provider, wanted.origin]);

  return (
    <div className="space-y-4">
      <Card className="p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold">Credentials without an account</h3>
            <p className="text-[11px] text-fg-subtle">
              A machine found these but couldn't tell which account they belong to. Pick the
              account and future data is filed under it.
            </p>
          </div>
          {items.length > 1 ? (
            <Button size="sm" onClick={() => setResolving('all')}>
              Assign all ({items.length})
            </Button>
          ) : null}
        </div>
        <QueryBoundary
          query={untagged}
          loading={<Skeleton className="mt-3 h-12 w-full" />}
          isEmpty={() => items.length === 0}
          empty={
            <EmptyState
              icon={CircleCheck}
              title="Every credential has an account"
              description="Nothing is waiting to be mapped."
            />
          }
        >
          {() => (
            <ul className="mt-2 divide-y divide-edge" aria-label="Credentials without an account">
              {items.map((item) => (
                <li
                  key={`${item.sidecar_id}/${item.provider_id}/${item.credential_origin}`}
                  className="flex flex-wrap items-center justify-between gap-2 py-2.5"
                >
                  <div className="min-w-0">
                    <p className="text-[13px] font-medium">
                      {item.provider_id}
                      {sourceDescription(item).label ? (
                        <span className="text-[11px] font-normal text-fg-muted">
                          {' '}
                          {sourceLabel(item)}
                        </span>
                      ) : null}
                    </p>
                    <p className="text-[11px] text-fg-subtle">
                      <span className="font-mono">{displayOrigin(item.credential_origin)}</span>
                      {' · on '}
                      {sidecarLabel(names, item.sidecar_id)}
                      {' · first seen '}
                      {timeAgo(item.first_seen)}
                      {item.claimed_account_id ? ` · claims ${item.claimed_account_id}` : ''}
                    </p>
                  </div>
                  <Button size="sm" variant="secondary" onClick={() => setResolving(item)}>
                    Assign account
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </QueryBoundary>
      </Card>

      {pendingUsageEvents > 0 ? <PendingUsageEventsCard /> : null}

      <UntaggedCredentialsDialog
        open={resolving !== null}
        onClose={() => setResolving(null)}
        singleEntry={resolving && resolving !== 'all' ? resolving : undefined}
      />
    </div>
  );
}
