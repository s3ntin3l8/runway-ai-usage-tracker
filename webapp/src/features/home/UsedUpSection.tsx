// Accounts with nothing left to use. The only thing worth knowing about them is
// when they come back, so each one is a small tile instead of a card.

import { Link } from 'react-router';
import { Countdown } from '@/components/ui/Countdown';
import { StatusDot } from '@/components/ui/StatusDot';
import { maskAccountId } from '@/lib/accountDisplay';
import { cardName, chipLabel } from '@/lib/quota';
import { HOME_GRID, providerPath } from './layout';
import type { RiskItem } from './risk';

interface UsedUpSectionProps {
  items: RiskItem[]; // already filtered and sorted (usedUpItems)
  providerNames: Map<string, string>;
}

export function UsedUpSection({ items, providerNames }: UsedUpSectionProps) {
  if (items.length === 0) return null;
  return (
    <section aria-label="Used up" className="flex flex-col gap-2">
      <h2 className="text-xs font-semibold tracking-wide text-fg-subtle uppercase">Used up</h2>
      <ul className={HOME_GRID}>
        {items.map((item) => (
          <UsedUpTile key={item.key} item={item} providerNames={providerNames} />
        ))}
      </ul>
    </section>
  );
}

function UsedUpTile({
  item,
  providerNames,
}: {
  item: RiskItem;
  providerNames: Map<string, string>;
}) {
  const { entry, usedUp } = item;
  if (!usedUp) return null;
  const name = providerNames.get(entry.provider_id) ?? entry.provider_id;
  const account =
    entry.critical_gauge.account_label ??
    (entry.account_id !== 'default' ? maskAccountId(entry.account_id) : null);
  const window = chipLabel(
    usedUp.card,
    item.windows.map((w) => w.card),
  );
  return (
    <li className="min-w-0">
      <Link
        to={providerPath(entry.provider_id, entry.account_id)}
        className="flex min-h-11 items-center justify-between gap-3 rounded-md border border-edge bg-surface-1 px-3.5 py-2.5 text-[13px] transition-colors duration-150 hover:border-edge-strong sm:block"
      >
        <span className="flex min-w-0 items-center gap-2">
          <StatusDot status="critical" label="used up" />
          <span className="shrink-0 font-medium">{name}</span>
          {account ? <span className="truncate text-xs text-fg-subtle">{account}</span> : null}
        </span>
        <span className="flex shrink-0 items-baseline gap-1.5 text-xs text-fg-muted sm:mt-1 sm:pl-4">
          <span title={cardName(usedUp.card)}>
            {window} ·
          </span>
          {usedUp.returnAt ? (
            <Countdown
              until={usedUp.returnAt}
              prefix="back in"
              nowLabel="resetting now"
              className="font-sans text-fg"
            />
          ) : (
            <span>used up</span>
          )}
        </span>
      </Link>
    </li>
  );
}
