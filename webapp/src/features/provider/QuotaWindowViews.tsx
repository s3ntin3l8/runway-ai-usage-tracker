// The two views of one quota window on the Overview: the large one, with its
// pace and forecast spelled out, and the tile that selects a window.

import type { ReactNode, Ref } from 'react';
import type { LimitCard } from '@/api/types';
import { Badge } from '@/components/ui/Badge';
import { Countdown } from '@/components/ui/Countdown';
import { Gauge } from '@/components/ui/Gauge';
import { GaugeLegend } from '@/components/ui/GaugeLegend';
import { Skeleton } from '@/components/ui/Skeleton';
import { UntrackedSpendNote } from '@/components/ui/UntrackedSpendNote';
import { cn } from '@/lib/cn';
import { formatPct } from '@/lib/format';
import {
  cardHeroLabel,
  cardPct,
  cardStale,
  cardTooltip,
  chipLabel,
  forecastStatus,
  quotaUsedLabel,
  staleTitle,
  type QuotaStatus,
  type RiskWindow,
} from '@/lib/quota';
import { windowOutcome } from '@/lib/windowOutcome';

const OUTCOME_TEXT: Partial<Record<QuotaStatus, string>> = {
  critical: 'text-critical',
  warning: 'text-warning',
};

const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

function pace({ card, forecast }: RiskWindow): string | null {
  const used = cardPct(card);
  const glide = forecast?.glide_pct;
  if (used == null || glide == null) return null;
  if (used > glide + 4) return `${Math.round(used - glide)}% ahead`;
  if (used < glide - 4) return `${Math.round(glide - used)}% under`;
  return 'On pace';
}

function StaleBadge({ card }: { card: LimitCard }) {
  if (!cardStale(card)) return null;
  return (
    <Badge variant="outline" className="text-[10px]" title={staleTitle(card)}>
      Stale
    </Badge>
  );
}

function Figure({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] text-fg-subtle">{label}</dt>
      <dd className={cn('mt-0.5 text-sm font-semibold', className)}>{children}</dd>
    </div>
  );
}

export function QuotaWindowLarge({
  window,
  siblings,
  loading,
  headingRef,
}: {
  window: RiskWindow;
  siblings: LimitCard[];
  loading: boolean; // the forecast is still on its way
  headingRef?: Ref<HTMLHeadingElement>;
}) {
  const { card, forecast, status } = window;
  const pct = cardPct(card);
  const hero = pct != null ? formatPct(pct) : (card.remaining ?? '—');
  const outcome = windowOutcome(window);
  const glide = forecast?.glide_pct ?? null;
  const pending = <Skeleton className="h-5 w-16" />;
  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-3">
        <p>
          <span
            className="font-mono text-3xl font-semibold tabular"
            title={cardTooltip(card)}
            aria-label={cardHeroLabel(card, hero)}
          >
            {hero}
          </span>
          {pct != null ? <span className="text-[13px] text-fg-subtle"> used</span> : null}
        </p>
        <div className="flex min-w-0 items-center gap-2">
          <StaleBadge card={card} />
          <h3
            ref={headingRef}
            tabIndex={-1}
            className="truncate rounded-sm text-[13px] font-semibold outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {chipLabel(card, siblings)}
          </h3>
        </div>
      </div>
      <Gauge
        pct={pct}
        status={status}
        glide={glide}
        projected={forecast?.projected_pct}
        projectedStatus={forecastStatus(forecast)}
        size="2xl"
        className="mt-4"
        label={quotaUsedLabel(card)}
      />
      <GaugeLegend
        projection={pct != null && pct < 100 && (forecast?.projected_pct ?? 0) > pct}
        marker={glide != null && glide > 0 && glide < 100 ? 'where you should be' : null}
        className="mt-3"
      />
      <UntrackedSpendNote card={card} />
      <dl className="mt-5 grid grid-cols-3 gap-3">
        <Figure label="Pace">{loading ? pending : (pace(window) ?? '—')}</Figure>
        <Figure
          label="At the reset"
          className={loading || !outcome ? undefined : OUTCOME_TEXT[outcome.status]}
        >
          {loading
            ? pending
            : outcome
              ? capitalize(outcome.text.replace(/ at reset$/, ''))
              : 'Not enough data'}
        </Figure>
        <Figure label="Resets in">
          {card.reset_at ? (
            <Countdown
              until={card.reset_at}
              prefix=""
              className="font-sans text-sm font-semibold text-fg"
            />
          ) : (
            '—'
          )}
        </Figure>
      </dl>
    </div>
  );
}

export function QuotaWindowTile({
  window,
  siblings,
  onSelect,
}: {
  window: RiskWindow;
  siblings: LimitCard[];
  onSelect: () => void;
}) {
  const { card, forecast, status } = window;
  const pct = cardPct(card);
  const outcome = windowOutcome(window);
  const detail = cardTooltip(card);
  return (
    // Its text is its accessible name, so what is read out is what is shown.
    <button
      type="button"
      onClick={onSelect}
      className="flex min-w-0 flex-col rounded-md border border-edge px-3 py-2.5 text-left transition-colors duration-150 outline-none hover:border-edge-strong hover:bg-surface-2 focus-visible:ring-2 focus-visible:ring-accent"
    >
      <span className="flex items-baseline justify-between gap-2">
        <span className="truncate text-[13px] font-medium">{chipLabel(card, siblings)}</span>{' '}
        <span className="font-mono text-[13px] font-semibold tabular" title={detail}>
          {pct != null ? formatPct(pct) : (card.remaining ?? '—')}{' '}
          <span className="sr-only">
            {[pct != null ? 'used' : null, detail].filter(Boolean).join(', ')}
          </span>
        </span>
      </span>{' '}
      <span aria-hidden className="mt-2 block">
        <Gauge
          pct={pct}
          status={status}
          glide={forecast?.glide_pct}
          projected={forecast?.projected_pct}
          projectedStatus={forecastStatus(forecast)}
          size="lg"
          label={quotaUsedLabel(card)}
        />
      </span>
      <span className="mt-2 flex min-h-4 items-center justify-between gap-2 text-[11px] text-fg-subtle">
        <span className="flex items-center gap-2">
          <Countdown
            until={card.reset_at}
            nowLabel="resetting now"
            className="font-sans text-[11px] text-fg-subtle"
          />{' '}
          <StaleBadge card={card} />
        </span>{' '}
        {outcome ? (
          <span
            className={cn(
              'text-right',
              OUTCOME_TEXT[outcome.status],
              outcome.status !== 'ok' && 'font-medium',
            )}
          >
            {outcome.text}
          </span>
        ) : null}
      </span>
      <UntrackedSpendNote card={card} />
    </button>
  );
}
