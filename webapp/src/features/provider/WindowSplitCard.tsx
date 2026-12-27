// Who used the quota window that is selected in the quota card: by machine when
// several feed the account, by model otherwise.

import { useMemo } from 'react';
import type { FleetEntry, LimitCard, WindowAggregation } from '@/api/types';
import { relabelSidecarSplit, useSidecarNames } from '@/features/fleet/queries';
import { useUsageSource } from '@/hooks/useUsageSource';
import { chipLabel } from '@/lib/quota';
import { fixedRange } from '@/lib/timeRange';
import { useProviderCumulativeRange } from './queries';
import { coversRange, quotaWindowRange } from './quotaWindowRange';
import { SourceSplitCard } from './SourceSplitCard';
import { getWindowSplit } from './sourceSplitConfig';

type Split = Pick<WindowAggregation, 'by_model' | 'by_sidecar'>;

// A pool or a single model has its own limit, but usage is recorded per model,
// and which pool a model counts towards is not known. So say what is counted.
function splitNote(card: LimitCard, siblings: LimitCard[]): string {
  const label = chipLabel(card, siblings);
  // The label names the part only where the account has more than one.
  const isPart = label.includes(' · ');
  return `${label} window${isPart ? ', all models' : ''}`;
}

export function WindowSplitCard({
  entry,
  card,
  siblings,
  excludeCache,
}: {
  entry: FleetEntry;
  card: LimitCard | null; // null until it is clear which window comes first
  siblings: LimitCard[];
  excludeCache: boolean;
}) {
  const [sidecarId] = useUsageSource();
  const sidecarNames = useSidecarNames();

  const range = card ? quotaWindowRange(card) : null;
  // The fleet response already carries the longest window.
  const longest = entry.window_aggregations?.longest;
  const sent = range && longest && coversRange(range, longest) ? longest : null;
  const fetched = useProviderCumulativeRange(
    entry.provider_id,
    entry.account_id,
    fixedRange(range ?? { since: '', until: '' }),
    range !== null && sent === null,
  );

  const data = fetched.data;
  const bucket = data?.cumulative.find(
    (c) => c.provider_id === entry.provider_id && c.account_id === entry.account_id,
  )?.[data.current_month_key];
  const live = bucket && typeof bucket !== 'string' ? bucket : null;
  const usage: Split | null = sent ?? (range ? (live as Split | null) : null);

  const { title, split, splitIsSidecar } = getWindowSplit(usage, sidecarId);
  const named = useMemo(
    () => (splitIsSidecar ? relabelSidecarSplit(split, sidecarNames) : split),
    [splitIsSidecar, split, sidecarNames],
  );

  let emptyText = 'No activity in the current window.';
  if (!range) emptyText = 'No start time known for this window.';
  else if (!sent && fetched.isError) emptyText = 'Could not load the usage in this window.';

  return (
    <SourceSplitCard
      title={title}
      note={card ? splitNote(card, siblings) : undefined}
      split={named}
      isLoading={!card || (range !== null && !sent && fetched.isPending)}
      emptyText={emptyText}
      excludeCache={excludeCache}
    />
  );
}
