import { CreditBreakdown } from '@/components/ui/CreditBreakdown';
import { FreeModels } from '@/components/ui/FreeModels';
import { UntrackedSpendNote } from '@/components/ui/UntrackedSpendNote';
// All-providers grid. A quota card features the account's most urgent window
// and shows the next three as mini bars, so every quota card has the same
// height for any number of windows. In "My order" the cards can be dragged
// (dnd-kit), persisted via PUT /system/dashboard-layout. Keyboard + touch
// sensors included; pointer drags need 8px of travel so taps stay taps.

import { useEffect } from 'react';
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  TouchSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core';
import {
  SortableContext,
  arrayMove,
  rectSortingStrategy,
  sortableKeyboardCoordinates,
  useSortable,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { Link, useNavigate } from 'react-router';
import { TokenBar } from '@/components/charts/TokenBar';
import { Badge } from '@/components/ui/Badge';
import { Card } from '@/components/ui/Card';
import { Countdown } from '@/components/ui/Countdown';
import { Gauge } from '@/components/ui/Gauge';
import { ProviderGlyph } from '@/components/ui/ProviderGlyph';
import { StatusDot } from '@/components/ui/StatusDot';
import { useExcludeCache } from '@/hooks/useExcludeCache';
import { cn } from '@/lib/cn';
import { formatCurrency, formatNumber, formatPct, formatTokens, timeAgo } from '@/lib/format';
import { setPullToRefreshSuspended } from '@/lib/pullToRefresh';
import {
  cardHeroLabel,
  cardHeroText,
  cardKind,
  cardPct,
  cardStale,
  cardStatus,
  cardTooltip,
  chipLabel,
  forecastStatus,
  isUsedUp,
  quotaUsedLabel,
  staleTitle,
  tokenUsageTotal,
  windowLabel,
} from '@/lib/quota';
import { formatLocalDateTime } from '@/lib/tz';
import { HOME_GRID, providerPath } from './layout';
import { providerStatus, type RiskItem, type RiskWindow } from './risk';

const MINI_BARS = 3;

interface ProviderGridProps {
  items: RiskItem[]; // already in display order
  providerNames: Map<string, string>;
  // Absent when the grid is sorted by urgency: there is nothing to drag then.
  onReorder?: (orderedKeys: string[]) => void;
  // Sits next to the heading (the order switch).
  headerAction?: React.ReactNode;
}

export function ProviderGrid({
  items,
  providerNames,
  onReorder,
  headerAction,
}: ProviderGridProps) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 8 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 250, tolerance: 8 } }),
    // Space starts the keyboard drag, Enter opens the provider. The default
    // (Space AND Enter) would swallow Enter — and Enter is the key the card
    // needs for its own role="button" contract.
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
      keyboardCodes: { start: ['Space'], cancel: ['Escape'], end: ['Space', 'Tab'] },
    }),
  );

  // Safety net: onDragEnd/onDragCancel normally clear the suspend flag, but a
  // mid-drag unmount (e.g. the underlying fleet data refetches to empty, or
  // the user navigates away) skips both — DndContext gives no unmount hook of
  // its own. Without this, the flag could stay stuck true and permanently
  // disable pull-to-refresh for the rest of the session.
  useEffect(() => () => setPullToRefreshSuspended(false), []);

  const handleDragEnd = (event: DragEndEvent) => {
    setPullToRefreshSuspended(false);
    const { active, over } = event;
    if (!onReorder || !over || active.id === over.id) return;
    const keys = items.map((i) => i.key);
    const next = arrayMove(keys, keys.indexOf(String(active.id)), keys.indexOf(String(over.id)));
    onReorder(next);
  };

  // One card with an account line gives all headers that height, so the bars of
  // a row stay level.
  const twoLineHeader = items.some((i) => i.accountName !== null);

  return (
    <section aria-label="All providers" className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h2 className="text-xs font-semibold tracking-wide text-fg-subtle uppercase">Providers</h2>
        {items.some(showsProjection) ? <BarLegend /> : null}
        {headerAction}
      </div>
      <DndContext
        sensors={sensors}
        collisionDetection={closestCenter}
        // Suspend the app-wide pull-to-refresh gesture (AppShell) for the
        // duration of a drag — see lib/pullToRefresh.ts. dnd-kit only calls
        // onDragStart once its own activation constraint (delay+tolerance for
        // touch) is satisfied, so a fast downward swipe never triggers this
        // and still reaches the pull-to-refresh gesture untouched.
        onDragStart={() => setPullToRefreshSuspended(true)}
        onDragEnd={handleDragEnd}
        onDragCancel={() => setPullToRefreshSuspended(false)}
      >
        <SortableContext items={items.map((i) => i.key)} strategy={rectSortingStrategy}>
          <div className={HOME_GRID}>
            {items.map((item) => (
              <SortableProviderCard
                key={item.key}
                item={item}
                providerNames={providerNames}
                draggable={onReorder !== undefined}
                twoLineHeader={twoLineHeader}
              />
            ))}
          </div>
        </SortableContext>
      </DndContext>
    </section>
  );
}

// Whether a bar on the card has a hatch: the lead's or a visible mini bar's.
// The same rule as in Gauge, which draws one only above the used value.
function showsProjection(item: RiskItem): boolean {
  return item.windows.slice(0, 1 + MINI_BARS).some(({ card, forecast }) => {
    const pct = cardPct(card);
    return pct != null && pct < 100 && (forecast?.projected_pct ?? 0) > pct;
  });
}

// What the bars show besides the used part. Hidden from assistive technology:
// every bar describes its own projection and marker there.
function BarLegend() {
  return (
    <div
      aria-hidden
      data-testid="bar-legend"
      className="order-last flex w-full items-center gap-4 text-[11px] text-fg-subtle sm:order-none sm:ml-auto sm:w-auto"
    >
      <span className="flex items-center gap-1.5">
        <span
          className="h-2 w-5 rounded-full text-fg-muted"
          style={{
            backgroundImage:
              'repeating-linear-gradient(115deg, currentColor 0 3px, transparent 3px 7px)',
          }}
        />
        expected by reset
      </span>
      <span className="flex items-center gap-1.5">
        <span className="h-2 w-[3px] rounded-full bg-fg" />
        even pace
      </span>
    </div>
  );
}

// A weekday is only clear within the coming week; later than that needs a date.
function runOutTime(iso: string): string {
  const withinWeek = Date.parse(iso) - Date.now() < 6 * 86_400_000;
  return formatLocalDateTime(
    iso,
    withinWeek
      ? { weekday: 'short', hour: '2-digit', minute: '2-digit' }
      : { month: 'short', day: 'numeric' },
  );
}

// Where the lead window is heading, right-aligned under its bar.
function Outcome({ window }: { window: RiskWindow }) {
  const { card, forecast } = window;
  if (card.error_type) return <span className="text-critical">collector error</span>;
  if (isUsedUp(card)) return <span className="font-medium text-critical">used up</span>;
  if (forecast?.status === 'risk' && forecast.projected_limit_hit_at) {
    return (
      <span className="font-medium text-critical">
        runs out{' '}
        {runOutTime(forecast.projected_limit_hit_at)}
      </span>
    );
  }
  if (forecast?.projected_pct == null) return null;
  const status = forecastStatus(forecast);
  const pct = Math.round(forecast.projected_pct);
  return (
    <span
      className={cn(
        status === 'critical' && 'font-medium text-critical',
        status === 'warning' && 'font-medium text-warning',
      )}
    >
      {/* "100%" reads like running out, but without a risk the quota lasts. */}
      {pct >= 100 && status !== 'critical' ? 'just lasts until reset' : `${pct}% at reset`}
    </span>
  );
}

// The next windows after the lead. The row keeps its height when it is empty.
function MiniBars({ item, excludeCache }: { item: RiskItem; excludeCache: boolean }) {
  const siblings = item.windows.map((w) => w.card);
  const others = item.windows.slice(1);
  const hidden = others.length - MINI_BARS;
  return (
    <div className="mt-3 grid h-8 grid-cols-[repeat(3,minmax(0,1fr))_1.25rem] gap-x-3 text-[11px]">
      {others.slice(0, MINI_BARS).map(({ card, forecast }, i) => {
        const label = chipLabel(card, siblings);
        const pct = cardPct(card);
        return (
          <div key={`${label}-${i}`} className="min-w-0">
            <p className="truncate leading-4 text-fg-subtle" title={label}>
              {label}
            </p>
            {pct != null ? (
              <div className="flex items-center gap-1.5 leading-4">
                <Gauge
                  pct={pct}
                  status={cardStatus(card)}
                  projected={forecast?.projected_pct}
                  projectedStatus={forecastStatus(forecast)}
                  size="sm"
                  className="min-w-0 flex-1"
                  label={`${label} quota used`}
                />
                <span className="tabular text-fg-muted">{Math.round(pct)}%</span>
              </div>
            ) : (
              <p className="truncate leading-4 text-fg-muted">{cardHeroText(card, excludeCache)}</p>
            )}
          </div>
        );
      })}
      {hidden > 0 ? (
        <span className="col-start-4 self-end text-right leading-4 text-fg-subtle">
          <span aria-hidden>+{hidden}</span>
          <span className="sr-only">
            {hidden} more {hidden === 1 ? 'quota' : 'quotas'}
          </span>
        </span>
      ) : null}
    </div>
  );
}

function SortableProviderCard({
  item,
  providerNames,
  draggable,
  twoLineHeader,
}: {
  item: RiskItem;
  providerNames: Map<string, string>;
  draggable: boolean;
  twoLineHeader: boolean;
}) {
  const navigate = useNavigate();
  const { excludeCache } = useExcludeCache();
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: item.key,
    disabled: !draggable,
  });
  // The whole card drags with a pointer. The key handler stays on the button
  // below, so keys pressed on a footer link never start a drag.
  const { onKeyDown: dragKeyDown, ...pointerListeners } = listeners ?? {};
  const { entry, lead } = item;
  const gauge = lead.card;
  const name = providerNames.get(entry.provider_id) ?? entry.provider_id;
  // Only set when the provider has several accounts (see buildRiskItems).
  const accountLabel = item.accountName;

  // From the same card as the name and account label, so the header describes one plan.
  const tier = entry.critical_gauge.tier ?? gauge.tier;
  const windowCards = item.windows.map((w) => w.card);

  // Classify the card so each kind renders a fitting hero metric.
  const kind = cardKind(gauge);

  // Spend cards have no derivable percentage so cardStatus returns 'unknown'.
  // Prefer 'ok' when we have real data so the StatusDot isn't always grey.
  // The derivation lives in risk.ts.
  const displayStatus = providerStatus(item);

  // Hero label for the aria-label — meaningful per kind.
  const heroLabel = cardHeroText(gauge, excludeCache);

  // The detail line rides along in the accessible name: the card is a
  // role="button", and children of a button are presentational, so a nested
  // aria-label would never be exposed.
  const accessibleHero = cardHeroLabel(gauge, heroLabel) ?? heroLabel;

  return (
    <Card
      ref={setNodeRef}
      {...pointerListeners}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      onClick={() => {
        if (!isDragging) void navigate(providerPath(entry.provider_id, entry.account_id));
      }}
      className={
        'flex cursor-pointer touch-manipulation flex-col p-3.5 transition-colors duration-150 hover:border-edge-strong ' +
        (isDragging ? 'z-10 opacity-80 shadow-lg' : '')
      }
    >
      {/* Keep the interactive card trigger separate from the footer so stale-reason
          links are siblings of role="button" rather than nested inside it, and keep
          stale dimming off the footer links so text-warning preserves WCAG AA contrast. */}
      <div
        // Without dragging, dnd-kit's attributes would announce a disabled
        // "sortable" on a button that works.
        {...(draggable ? attributes : {})}
        role="button"
        tabIndex={0}
        aria-label={
          accountLabel ? `${name} (${accountLabel}), ${accessibleHero}` : `${name}, ${accessibleHero}`
        }
        onKeyDown={(e) => {
          // Enter opens the provider detail — the card body declares role="button",
          // so Enter has to activate it.
          if (e.key === 'Enter') {
            e.preventDefault();
            void navigate(providerPath(entry.provider_id, entry.account_id));
            return;
          }
          // Space is the keyboard drag key. The sensor's own handler has to see
          // it: the card's onKeyDown used to REPLACE the spread's listener (it
          // came last in the prop order), so the KeyboardSensor never received
          // a keydown and the grid could only be reordered with a pointer.
          // While a drag is running the sensor ends it from its own window
          // listener — re-invoking the activator here would restart it first.
          if (isDragging) return;
          (dragKeyDown as React.KeyboardEventHandler | undefined)?.(e);
        }}
        className={
          'rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-accent' +
          (cardStale(gauge) ? ' opacity-60' : '')
        }
      >
        <div className={cn('flex items-center gap-2.5', twoLineHeader && 'min-h-9')}>
        <ProviderGlyph providerId={entry.provider_id} name={name} className="size-6 text-[10px]" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13px] font-medium">{name}</p>
          {accountLabel ? (
            <p className="truncate text-[11px] text-fg-subtle">{accountLabel}</p>
          ) : null}
        </div>
        {tier ? <Badge variant="outline">{tier}</Badge> : null}
        <StatusDot status={displayStatus} pulse={displayStatus === 'critical'} />
      </div>

      {/* Hero block — swapped per card kind */}
      {kind === 'quota' && (
        <>
          <div className="mt-3 flex items-baseline justify-between gap-2">
            <span
              className="font-mono text-xl font-semibold tabular"
              title={cardTooltip(gauge)}
            >
              {formatPct(cardPct(gauge))}
            </span>
            <span className="truncate text-[11px] text-fg-subtle">
              {chipLabel(gauge, windowCards)}
            </span>
          </div>
          <Gauge
            pct={cardPct(gauge)}
            // The fill says how much is used; the forecast colours the hatch.
            status={lead.status}
            glide={lead.forecast?.glide_pct}
            projected={lead.forecast?.projected_pct}
            projectedStatus={forecastStatus(lead.forecast)}
            size="lg"
            className="mt-1.5"
            label={quotaUsedLabel(gauge)}
          />
        </>
      )}

      {kind === 'tokens' && (
        <>
          <div className="mt-3 flex items-baseline justify-between gap-2">
            <span className="font-mono text-lg font-semibold tabular">
              {formatTokens(tokenUsageTotal(gauge.token_usage, excludeCache) ?? gauge.used_value ?? null)}
            </span>
            <span className="truncate text-[11px] text-fg-subtle">
              tokens
              {windowLabel(gauge) ? ` · ${windowLabel(gauge)}` : ' · ∞'}
            </span>
          </div>
          {/* Token composition bar: remap unprefixed token_usage keys → prefixed TokenSliceKey */}
          <TokenBar
            tokens={{
              tokens_input: gauge.token_usage?.input,
              tokens_output: gauge.token_usage?.output,
              tokens_cache_read: gauge.token_usage?.cache_read,
              tokens_reasoning: gauge.token_usage?.reasoning,
            }}
            className="mt-1.5"
          />
        </>
      )}

      {kind === 'spend' && (
        <div className="mt-3 flex items-baseline justify-between gap-2">
          <span className="font-mono text-lg font-semibold tabular">
            {gauge.used_value != null
              ? formatCurrency(gauge.used_value, gauge.currency)
              : (gauge.remaining ?? '—')}
          </span>
          <span className="truncate text-[11px] text-fg-subtle">
            {gauge.unit || (windowLabel(gauge) ?? gauge.service_name)}
          </span>
        </div>
      )}

      {kind === 'spend' && gauge.credit_breakdown ? <CreditBreakdown entries={gauge.credit_breakdown} compact /> : null}

      <FreeModels models={entry.critical_gauge.free_models} />
      </div>
      <div
        className={cn(
          'flex items-center justify-between gap-2 text-[11px] text-fg-subtle',
          // Quota cards carry the mini bars below; other kinds end here, and
          // the row's tallest card decides how far down that is.
          kind === 'quota' ? 'mt-2' : 'mt-auto pt-2.5',
        )}
      >
        <div className={cardStale(gauge) ? 'opacity-60' : undefined}>
          {kind === 'quota' ? (
            <span title={`updated ${timeAgo(gauge.updated_at)}`}>
              <Countdown
                until={gauge.reset_at}
                nowLabel="resetting now"
                className="font-sans text-[11px]"
              />
            </span>
          ) : gauge.msgs != null ? (
            <span>{formatNumber(gauge.msgs)} msgs</span>
          ) : null}
        </div>
        {cardStale(gauge) ? (
          gauge.stale_reason === 'no_credential' ? (
            <Link
              to="/settings/providers"
              onClick={(e) => e.stopPropagation()}
              aria-label={`No credential, reconnect — ${name}`}
              title={staleTitle(gauge)}
              className="font-medium text-warning underline underline-offset-2 hover:text-fg"
            >
              No credential, reconnect
            </Link>
          ) : gauge.stale_reason === 'credential_failing' ? (
            <Link
              to="/fleet"
              onClick={(e) => e.stopPropagation()}
              aria-label={`Credential failing — ${name}`}
              title={staleTitle(gauge)}
              className="font-medium text-warning underline underline-offset-2 hover:text-fg"
            >
              Credential failing
            </Link>
          ) : (
            <span className="text-warning" title={staleTitle(gauge)}>
              Stale
            </span>
          )
        ) : kind === 'quota' ? (
          <Outcome window={lead} />
        ) : (
          <span>{timeAgo(gauge.updated_at)}</span>
        )}
      </div>
      {item.windows.length > 1 ? (
        <MiniBars item={item} excludeCache={excludeCache} />
      ) : kind === 'quota' ? (
        // The same height as the mini bars; the note is the one thing a
        // single-window account may have to say here. leading-4 makes two lines
        // fit exactly, and a longer note grows the card instead of being cut.
        <div className="mt-1.5 min-h-[2.375rem] leading-4">
          <UntrackedSpendNote card={gauge} />
        </div>
      ) : null}
    </Card>
  );
}
