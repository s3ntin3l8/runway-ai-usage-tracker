import { cn } from '@/lib/cn';

// What a quota bar shows besides the used part. Hidden from assistive
// technology: every bar describes its own projection and marker there.
export function GaugeLegend({
  projection,
  marker,
  className,
}: {
  projection: boolean;
  marker: string | null; // what the marker stands for; null when there is none
  className?: string;
}) {
  if (!projection && !marker) return null;
  return (
    <div
      aria-hidden
      data-testid="bar-legend"
      className={cn('flex items-center gap-4 text-[11px] text-fg-subtle', className)}
    >
      {projection ? (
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
      ) : null}
      {marker ? (
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-[3px] rounded-full bg-fg" />
          {marker}
        </span>
      ) : null}
    </div>
  );
}
