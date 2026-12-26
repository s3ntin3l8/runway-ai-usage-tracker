import type { MonthChange } from '@/lib/monthComparison';

const ARROW = { up: '↑', down: '↓' } as const;

// The change since last month, next to the value it belongs to. Neutral on
// purpose: on a subscription this is usage value, so less is not money saved
// and more is not money lost.
export function MonthChangeLabel({ change }: { change: MonthChange }) {
  return (
    <span className="text-[13px] font-semibold whitespace-nowrap text-fg">
      {change.direction === 'same' ? (
        'same'
      ) : (
        <>
          <span aria-hidden>{ARROW[change.direction]} </span>
          <span className="sr-only">{change.direction} </span>
          {change.amount}
        </>
      )}
    </span>
  );
}
