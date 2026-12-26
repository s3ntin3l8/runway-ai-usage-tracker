// Shared by every card section on Home, so their edges line up. The two widest
// steps are rem like Tailwind's own breakpoints: it can only sort a min-width
// variant against `2xl` when both use the same unit.
export const HOME_GRID =
  'grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 min-[137.5rem]:grid-cols-5 min-[175rem]:grid-cols-6';

// The next-up strip and the monthly tiles. On phones the wrapper disappears, so
// the tiles can move below the provider cards (order-1, which the archived and
// merged lists share to stay last); on the widest screens both share one row of
// the six card columns: four tiles, then the strip.
export const SUMMARY_GRID =
  'contents sm:flex sm:flex-col sm:gap-5 min-[175rem]:grid min-[175rem]:grid-cols-6 min-[175rem]:gap-3';

// The four monthly tiles. A 4-tile row cannot share the 3-column step, but on
// the widest screens it takes the card columns instead of stretching past them.
export const TILE_GRID =
  'grid grid-cols-2 gap-3 max-sm:order-1 lg:grid-cols-4 min-[137.5rem]:grid-cols-5 min-[175rem]:col-span-4 min-[175rem]:grid-cols-4';

// The next-up strip's place in SUMMARY_GRID: the last two of its six columns.
export const NEXT_UP_PLACE = 'min-[175rem]:order-1 min-[175rem]:col-span-2';

export function providerPath(providerId: string, accountId: string): string {
  const account =
    accountId && accountId !== 'default' ? `?account=${encodeURIComponent(accountId)}` : '';
  return `/provider/${encodeURIComponent(providerId)}${account}`;
}
