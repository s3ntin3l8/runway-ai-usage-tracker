// Which provider to use now and which tight quota comes back first.

import { useId } from 'react';
import { Link } from 'react-router';
import { Card } from '@/components/ui/Card';
import { Countdown } from '@/components/ui/Countdown';
import { ProviderGlyph } from '@/components/ui/ProviderGlyph';
import { Skeleton } from '@/components/ui/Skeleton';
import { cn } from '@/lib/cn';
import { providerPath } from './layout';
import { freesUpNext, mostRoom } from './nextUp';
import type { RiskItem } from './risk';

// The last two columns of SUMMARY_GRID's widest layout.
const PLACE = 'min-[175rem]:order-1 min-[175rem]:col-span-2';

interface NextUpStripProps {
  items: RiskItem[];
  providerNames: Map<string, string>;
  // Without the forecast an account about to run out can look like the best choice.
  loading?: boolean;
}

export function NextUpStrip({ items, providerNames, loading = false }: NextUpStripProps) {
  // With one account there is nothing to choose, and its card says the rest.
  if (items.length < 2) return null;
  if (loading) return <Skeleton className={cn('h-[72px]', PLACE)} />;
  const room = mostRoom(items);
  const freesUp = freesUpNext(items);
  if (room.length === 0 && freesUp.length === 0) return null;
  const both = room.length > 0 && freesUp.length > 0;
  return (
    <section aria-label="Next up" className={PLACE}>
      <Card
        className={cn(
          'grid h-full divide-y divide-edge',
          both && 'sm:grid-cols-[2fr_3fr] sm:divide-x sm:divide-y-0',
        )}
      >
        {room.length > 0 ? (
          <Group title="Most room right now">
            {room.map(({ item, pct, part }) => (
              <Entry key={item.key} item={item} providerNames={providerNames}>
                {part ? <span>{part}</span> : null}
                <span className="tabular">{Math.round(pct)}% used</span>
              </Entry>
            ))}
          </Group>
        ) : null}
        {freesUp.length > 0 ? (
          <Group title="Frees up next">
            {freesUp.map(({ item, window, resetAt }) => (
              <Entry key={item.key} item={item} providerNames={providerNames}>
                <span>{window}</span>
                <Countdown
                  until={resetAt}
                  prefix="in"
                  nowLabel="now"
                  className="font-sans text-fg"
                />
              </Entry>
            ))}
          </Group>
        ) : null}
      </Card>
    </section>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  const id = useId();
  return (
    <div className="min-w-0 px-4 pt-3 pb-1 sm:pb-3">
      <h2 id={id} className="text-[11px] font-medium text-fg-subtle">
        {title}
      </h2>
      <ul
        aria-labelledby={id}
        className="flex flex-col sm:mt-1.5 sm:flex-row sm:flex-wrap sm:gap-x-5 sm:gap-y-1"
      >
        {children}
      </ul>
    </div>
  );
}

function Entry({
  item,
  providerNames,
  children,
}: {
  item: RiskItem;
  providerNames: Map<string, string>;
  children: React.ReactNode;
}) {
  const { entry, accountName } = item;
  const name = providerNames.get(entry.provider_id) ?? entry.provider_id;
  return (
    <li className="min-w-0">
      <Link
        to={providerPath(entry.provider_id, entry.account_id)}
        className="flex min-h-11 items-center gap-2 text-xs text-fg-muted transition-colors duration-150 hover:text-fg sm:min-h-6"
      >
        <ProviderGlyph providerId={entry.provider_id} name={name} className="size-5 text-[9px]" />
        <span className="truncate font-medium text-fg">{name}</span>
        {accountName ? <span className="truncate text-fg-subtle">{accountName}</span> : null}
        <span className="ml-auto flex shrink-0 items-baseline gap-1.5 sm:ml-0">{children}</span>
      </Link>
    </li>
  );
}
