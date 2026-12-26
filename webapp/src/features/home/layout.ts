// Shared by every card section on Home, so their edges line up. The two widest
// steps are rem like Tailwind's own breakpoints: it can only sort a min-width
// variant against `2xl` when both use the same unit.
export const HOME_GRID =
  'grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 min-[137.5rem]:grid-cols-5 min-[175rem]:grid-cols-6';

// The four monthly tiles. A 4-tile row cannot share the 3-column step, but on
// the widest screens it takes the card columns instead of stretching past them.
export const STRIP_GRID =
  'grid grid-cols-2 gap-3 lg:grid-cols-4 min-[137.5rem]:grid-cols-5 min-[175rem]:grid-cols-6';

export function providerPath(providerId: string, accountId: string): string {
  const account =
    accountId && accountId !== 'default' ? `?account=${encodeURIComponent(accountId)}` : '';
  return `/provider/${encodeURIComponent(providerId)}${account}`;
}
