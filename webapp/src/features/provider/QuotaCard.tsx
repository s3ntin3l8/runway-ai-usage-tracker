// The quota windows of one account. One window gets the space, with its chart;
// the others are tiles below it, and selecting one moves it to the top.

import { useRef, useState, type ReactNode } from 'react';
import type { FleetEntry, ForecastEntry, LimitCard } from '@/api/types';
import { TrajectoryChart } from '@/components/charts/TrajectoryChart';
import { Card, CardContent } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { cn } from '@/lib/cn';
import { formatPct } from '@/lib/format';
import { cardPct, chipLabel, rankWindows, type RiskWindow } from '@/lib/quota';
import { windowOutcome } from '@/lib/windowOutcome';
import { QuotaWindowLarge, QuotaWindowTile } from './QuotaWindowViews';

// What makes a window the same one after a refetch.
const windowKey = (card: LimitCard) =>
  [card.window_type, card.variant ?? '', card.model_id ?? ''].join('|');

// "61% used", or what is left for a card without a percentage.
function usedText(card: LimitCard): string {
  const pct = cardPct(card);
  return pct != null ? `${formatPct(pct)} used` : (card.remaining ?? 'unknown');
}

// What a screen reader hears after another window was selected.
function windowSummary(window: RiskWindow, siblings: LimitCard[]): string {
  const outcome = windowOutcome(window)?.text;
  const label = chipLabel(window.card, siblings);
  return `Showing ${label}: ${usedText(window.card)}${outcome ? `, ${outcome}` : ''}`;
}

export function QuotaCard({
  entry,
  forecasts,
  loading,
  forecastError,
  children,
}: {
  entry: FleetEntry;
  forecasts: ForecastEntry[];
  loading: boolean;
  // Takes the chart's place when the forecast could not be loaded.
  forecastError?: ReactNode;
  // What belongs to the selected window, shown under the card. The window is
  // null until it is clear which one comes first.
  children?: (selected: LimitCard | null, siblings: LimitCard[]) => ReactNode;
}) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState('');
  const heading = useRef<HTMLHeadingElement>(null);

  const windows = rankWindows([entry.critical_gauge, ...entry.secondary_limits], forecasts);
  const siblings = windows.map((w) => w.card);
  const chosen = windows.find((w) => windowKey(w.card) === selectedKey);
  // Forget a window that is gone, so the card does not jump back if it returns.
  if (selectedKey !== null && !chosen) setSelectedKey(null);
  const selected = chosen ?? windows[0]; // the most urgent
  const others = windows.filter((w) => w !== selected);
  // Which window comes first depends on the forecast. Showing one before it is
  // here could swap it for another a moment later.
  const undecided = loading && others.length > 0;

  return (
    <section aria-labelledby="quota-windows" className="flex flex-col gap-4">
      <h2 id="quota-windows" className="sr-only">
        Quota windows
      </h2>
      <p role="status" className="sr-only">
        {announcement}
      </p>
      <Card>
        <CardContent className="p-4 sm:p-5">
          {undecided ? (
            <Skeleton className="h-72 w-full" />
          ) : (
            <>
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2 lg:gap-8">
                <QuotaWindowLarge
                  window={selected}
                  siblings={siblings}
                  loading={loading}
                  headingRef={heading}
                />
                <div className="min-h-[11rem] min-w-0">
                  {loading ? (
                    <Skeleton className="h-full min-h-[11rem] w-full" />
                  ) : forecastError ? (
                    forecastError
                  ) : selected.forecast?.series?.length ? (
                    <TrajectoryChart
                      forecast={selected.forecast}
                      className="h-full min-h-[11rem] w-full"
                    />
                  ) : (
                    <div className="flex h-full min-h-[11rem] items-center justify-center">
                      <p className="text-center text-xs text-fg-subtle">No trajectory yet.</p>
                    </div>
                  )}
                </div>
              </div>
              {others.length > 0 ? (
                <div
                  className={cn(
                    'mt-5 grid grid-cols-1 gap-3 border-t border-edge pt-4',
                    // One or two tiles share the row instead of leaving a hole.
                    others.length > 1 && 'sm:grid-cols-2',
                    others.length > 2 && 'lg:grid-cols-3',
                  )}
                >
                  {others.map((window, i) => (
                    <QuotaWindowTile
                      key={`${windowKey(window.card)}-${i}`}
                      window={window}
                      siblings={siblings}
                      onSelect={() => {
                        setSelectedKey(windowKey(window.card));
                        setAnnouncement(windowSummary(window, siblings));
                        // The tile is gone after this, so focus follows the window.
                        heading.current?.focus();
                      }}
                    />
                  ))}
                </div>
              ) : null}
            </>
          )}
        </CardContent>
      </Card>
      {children?.(undecided ? null : selected.card, siblings)}
    </section>
  );
}
