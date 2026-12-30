// Archived providers section — grid of archived cards with lifetime stats.
// Toggled from the home page top bar.

import { useQuery } from '@tanstack/react-query';
import { fetchArchivedProviders } from '@/api/endpoints';
import { queryKeys } from '@/lib/queryKeys';
import { useProviderConfigs } from '@/features/home/queries';
import { ArchivedCard } from './ArchivedCard';
import { HOME_GRID } from './layout';

export function ArchivedSection() {
  const archived = useQuery({
    queryKey: queryKeys.usage.archivedProviders,
    queryFn: fetchArchivedProviders,
    refetchInterval: 120_000,
  });
  const configs = useProviderConfigs();

  const items = archived.data?.archived ?? [];
  if (items.length === 0) return null;

  const nameMap = new Map(
    (configs.data?.providers ?? []).map((p) => [p.provider_id, p.name]),
  );

  return (
    <section aria-label="Archived providers" className="flex flex-col gap-2 max-sm:order-1">
      <h2 className="text-xs font-semibold tracking-wide text-fg-subtle uppercase">
        Archived
      </h2>
      <div className={HOME_GRID}>
        {items.map((item) => (
          <ArchivedCard
            key={`${item.provider_id}:${item.account_id}`}
            item={item}
            providerName={nameMap.get(item.provider_id) ?? item.provider_id}
          />
        ))}
      </div>
    </section>
  );
}
