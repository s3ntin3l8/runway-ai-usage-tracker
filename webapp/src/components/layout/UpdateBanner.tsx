// Slim, dismissible banner shown across all routes when a newer Runway server
// release is published. Notify-only: the SPA is baked into the server image, so
// updating means pulling a new image — we link to the GitHub releases page.

import { useQuery } from '@tanstack/react-query';
import { CircleArrowUp, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { fetchSettings } from '@/api/endpoints';
import { readDismissal, useBannerDismissal, writeDismissal } from '@/lib/bannerDismissal';
import { queryKeys } from '@/lib/queryKeys';

const RELEASES_URL = 'https://github.com/s3ntin3l8/runway-ai-usage-tracker/releases';
const DISMISS_PREFIX = 'runway:update-dismissed:';
const SNOOZE_PREFIX = 'runway:update-snoozed-until:';
const SNOOZE_DURATION_MS = 7 * 24 * 60 * 60 * 1000;
const ACTION_CLASS =
  'inline-flex shrink-0 items-center justify-center rounded-sm p-1 hover:bg-warning/10 min-h-11 min-w-11 lg:min-h-0 lg:min-w-0';

export function UpdateBanner() {
  // Reuses the cached settings query (BootGate primes it at boot — no new request).
  const { data } = useQuery({ queryKey: queryKeys.system.settings, queryFn: fetchSettings });
  const { isDismissed, dismiss } = useBannerDismissal();

  const latest = data?.latest_version ?? null;
  if (!data?.update_available || !latest) return null;

  // Keyed by version so a *newer* release re-shows even after a prior dismiss.
  const dismissKey = `${DISMISS_PREFIX}${latest}`;
  if (isDismissed(dismissKey)) return null;

  return <AvailableUpdate key={latest} latest={latest} onDismiss={() => dismiss(dismissKey)} />;
}

function AvailableUpdate({ latest, onDismiss }: { latest: string; onDismiss: () => void }) {
  const snoozeKey = `${SNOOZE_PREFIX}${latest}`;
  const [snoozedUntil, setSnoozedUntil] = useState(() => {
    const deadline = Number(readDismissal(snoozeKey));
    return Number.isFinite(deadline) && deadline > Date.now() ? deadline : 0;
  });

  useEffect(() => {
    if (!snoozedUntil) return;
    let timer: ReturnType<typeof setTimeout>;
    function checkExpiry() {
      const remaining = snoozedUntil - Date.now();
      if (remaining <= 0) {
        setSnoozedUntil(0);
      } else {
        timer = setTimeout(checkExpiry, Math.min(remaining, SNOOZE_DURATION_MS));
      }
    }
    // Recheck the clock when the timer fires, including after a backward clock change.
    timer = setTimeout(checkExpiry, Math.min(snoozedUntil - Date.now(), SNOOZE_DURATION_MS));
    return () => clearTimeout(timer);
  }, [snoozedUntil]);

  if (snoozedUntil) return null;

  function snooze() {
    const deadline = Date.now() + SNOOZE_DURATION_MS;
    writeDismissal(snoozeKey, String(deadline));
    setSnoozedUntil(deadline);
  }

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-edge bg-warning-muted px-4 py-2 text-[13px] text-warning lg:px-8">
      <CircleArrowUp className="size-4 shrink-0" aria-hidden />
      <p className="min-w-0 flex-1 basis-48">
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
      <div className="ml-auto flex items-center gap-1">
        <button type="button" onClick={snooze} className={ACTION_CLASS}>
          Remind me later
        </button>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss update notification"
          className={ACTION_CLASS}
        >
          <X className="size-3.5" aria-hidden />
        </button>
      </div>
    </div>
  );
}
