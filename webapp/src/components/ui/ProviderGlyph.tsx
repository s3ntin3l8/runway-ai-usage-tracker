// Provider mark: the real brand logo on a white "app-icon" chip when we vendor
// one (see providerIcons.ts), else a deterministic colored monogram tile so
// unknown providers still get a stable, distinct glyph.

import { cn } from '@/lib/cn';
import { providerIconUrl } from './providerIcons';

// Each tile pairs a chart colour with the text colour that reaches 4.5:1 on it in
// the current theme (`--chart-N-fg` in tokens.css): plain white failed on the
// lighter dark-theme chart colours.
const TILE_COLORS = [
  'bg-chart-1 text-chart-1-fg',
  'bg-chart-2 text-chart-2-fg',
  'bg-chart-3 text-chart-3-fg',
  'bg-chart-4 text-chart-4-fg',
  'bg-chart-5 text-chart-5-fg',
  'bg-chart-6 text-chart-6-fg',
];

function hash(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return Math.abs(h);
}

interface ProviderGlyphProps {
  providerId: string;
  name?: string;
  className?: string;
}

export function ProviderGlyph({ providerId, name, className }: ProviderGlyphProps) {
  const iconUrl = providerIconUrl(providerId);

  if (iconUrl) {
    return (
      <span
        aria-hidden
        className={cn(
          'inline-flex size-7 shrink-0 items-center justify-center overflow-hidden rounded-md bg-white ring-1 ring-black/10',
          className,
        )}
      >
        <img src={iconUrl} alt="" className="size-[72%] object-contain" loading="lazy" />
      </span>
    );
  }

  const label = (name || providerId).trim();
  const monogram = label.slice(0, 2).toUpperCase();
  const color = TILE_COLORS[hash(providerId) % TILE_COLORS.length];
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex size-7 shrink-0 items-center justify-center rounded-sm text-[11px] font-bold',
        color,
        className,
      )}
    >
      {monogram}
    </span>
  );
}
