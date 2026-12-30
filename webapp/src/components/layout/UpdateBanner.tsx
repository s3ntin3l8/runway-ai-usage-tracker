// Slim, dismissible banner shown across all routes when a newer Runway server
// release is published. Notify-only: the SPA is baked into the server image, so
// updating means pulling a new image — we link to the GitHub releases page.

import { useQuery } from '@tanstack/react-query';
import { CircleArrowUp, X } from 'lucide-react';
import { fetchSettings } from '@/api/endpoints';
import { useBannerDismissal } from '@/lib/bannerDismissal';

const RELEASES_URL = 'https://github.com/s3ntin3l8/runway-ai-usage-tracker/releases';
const DISMISS_PREFIX = 'runway:update-dismissed:';

export function UpdateBanner() {
  // Reuses the cached settings query (BootGate primes it at boot — no new request).
  const { data } = useQuery({ queryKey: ['system', 'settings'], queryFn: fetchSettings });
  const { isDismissed, dismiss } = useBannerDismissal();

  const latest = data?.latest_version ?? null;
  if (!data?.update_available || !latest) return null;

  // Keyed by version so a *newer* release re-shows even after a prior dismiss.
  const dismissKey = `${DISMISS_PREFIX}${latest}`;
  if (isDismissed(dismissKey)) return null;

  return (
    <div className="flex items-center gap-3 border-b border-edge bg-warning-muted px-4 py-2 text-[13px] text-warning lg:px-8">
      <CircleArrowUp className="size-4 shrink-0" aria-hidden />
      <p className="min-w-0 flex-1">
        Runway <span className="font-semibold">v{latest}</span> is available — pull the latest
        server image to update.{' '}
        <a
          href={RELEASES_URL}
          target="_blank"
          rel="noreferrer"
          className="font-medium underline underline-offset-2"
        >
          Release notes
        </a>
      </p>
      <button
        type="button"
        onClick={() => dismiss(dismissKey)}
        aria-label="Dismiss update notification"
        // Touch floor: a 14px icon with 4px of padding is a 22px target, and
        // the design system asks for 44px below the lg breakpoint. The same
        // idiom Button uses for its icon sizes.
        className="inline-flex shrink-0 items-center justify-center rounded-sm p-1 hover:bg-warning/10 min-h-11 min-w-11 lg:min-h-0 lg:min-w-0"
      >
        <X className="size-3.5" aria-hidden />
      </button>
    </div>
  );
}
