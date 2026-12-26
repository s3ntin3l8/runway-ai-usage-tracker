import type { QuotaStatus } from '@/lib/quota';
import { cn } from '@/lib/cn';

const FILL: Record<QuotaStatus, string> = {
  critical: 'bg-critical',
  warning: 'bg-warning',
  ok: 'bg-ok',
  unlimited: 'bg-unlimited',
  unknown: 'bg-unknown',
};

// The hatch paints in currentColor, so its status is a text utility.
const HATCH: Record<QuotaStatus, string> = {
  critical: 'text-critical',
  warning: 'text-warning',
  ok: 'text-ok',
  unlimited: 'text-unlimited',
  unknown: 'text-unknown',
};

interface GaugeProps {
  pct: number | null | undefined;
  status: QuotaStatus;
  className?: string;
  // h-1 hairline for dense lists, h-1.5 default, h-2 hero, h-3 chunky,
  // 2xl headline: its marker extends above and below the bar
  size?: 'sm' | 'md' | 'lg' | 'xl' | '2xl';
  // Optional glide-path marker (0–100): where usage *should* be if paced evenly
  // across the window. Rendered as a pronounced full-height tick.
  glide?: number | null;
  // Optional forecast (percent) for the window's reset: a hatched segment from
  // the used value up to it. Nothing is drawn unless it is above the used value.
  projected?: number | null;
  // Colours the hatch. A projection has its own status: 61% used is fine,
  // landing at 98% is not. Defaults to the status of the fill.
  projectedStatus?: QuotaStatus;
  // What the meter measures. `role="meter"` requires an accessible name: a
  // bare "42%" tells a screen-reader user nothing about what is at 42%.
  label?: string;
}

// Stripe and gap in px. The thin bars need a finer hatch to show any stripes.
const STRIPE = { sm: [2, 5], md: [3, 7], lg: [3, 7], xl: [4, 9], '2xl': [4, 9] } as const;

const HEIGHT = { sm: 'h-1', md: 'h-1.5', lg: 'h-2', xl: 'h-3', '2xl': 'h-[18px]' } as const;

// Linear quota bar. Values over 100% clamp visually but keep their label
// semantics (over-quota stays a full critical bar).
export function Gauge({
  pct,
  status,
  className,
  size = 'md',
  glide,
  projected,
  projectedStatus,
  label = 'Quota used',
}: GaugeProps) {
  const value = pct === null || pct === undefined || Number.isNaN(pct) ? null : pct;
  const width = value === null ? 0 : Math.min(100, Math.max(0, value));
  const showGlide = glide != null && !Number.isNaN(glide) && glide > 0 && glide < 100;
  const projectedWidth =
    value === null || projected == null || Number.isNaN(projected)
      ? 0
      : Math.min(100, Math.max(0, projected));
  const showProjection = projectedWidth > width;
  const [stripe, period] = STRIPE[size];
  const description = [
    showProjection ? `Projected to reach ${Math.round(projectedWidth)}% by the reset.` : null,
    showGlide
      ? 'The marker on the bar is the glide-path target — where usage should be if it is paced evenly across the window.'
      : null,
  ].filter(Boolean);
  const headline = size === '2xl';
  const track = 'relative isolate w-full overflow-hidden rounded-full bg-surface-3';
  const bar = (
    <>
      <div
        className={cn(
          'h-full rounded-full transition-[width] duration-300',
          FILL[status],
          // Keep the fill's rounded end above the hatch, which starts under it.
          showProjection && 'relative z-[1]',
        )}
        style={{ width: `${width}%` }}
      />
      {showProjection ? (
        <div
          aria-hidden
          data-testid="gauge-projection"
          className={cn('absolute inset-y-0 rounded-r-full', HATCH[projectedStatus ?? status])}
          style={{
            // Start at the centre of the fill's rounded end, so no gap shows there.
            left: `max(0px, calc(${width}% - ${headline ? 9 : 6}px))`,
            right: `${100 - projectedWidth}%`,
            backgroundImage: `repeating-linear-gradient(115deg, currentColor 0 ${stripe}px, transparent ${stripe}px ${period}px)`,
          }}
        />
      ) : null}
    </>
  );
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={value ?? undefined}
      aria-valuetext={value === null ? 'unknown' : `${value.toFixed(0)}% used`}
      // The hatch and the glide marker are decorative (aria-hidden), and the
      // marker's title is hover-only. The description carries the same
      // information to assistive technology.
      aria-description={description.length > 0 ? description.join(' ') : undefined}
      className={cn(headline ? 'relative w-full' : track, HEIGHT[size], className)}
    >
      {/* The track clips its content, so the headline marker sits outside it. */}
      {headline ? <div className={cn(track, 'h-full')}>{bar}</div> : bar}
      {showGlide ? (
        <div
          aria-hidden
          title="glide-path target — where you should be if pacing evenly"
          className={cn(
            'absolute z-[2] -translate-x-1/2 rounded-full bg-fg',
            headline ? '-inset-y-[5px] w-1 ring-2 ring-surface-1' : 'inset-y-0 w-[3px] ring-1 ring-canvas/60',
          )}
          style={{ left: `${glide}%` }}
        />
      ) : null}
    </div>
  );
}
