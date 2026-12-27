import type { CumulativeModelBucket, WindowAggregation } from '@/api/types';

export interface WindowSplit {
  title: string;
  split: Record<string, CumulativeModelBucket>;
  // Keys are sidecar ids (not model ids), so a view should show them as machine names.
  splitIsSidecar: boolean;
}

// One object for "nothing", so a memo over the split keeps its value.
const EMPTY: Record<string, CumulativeModelBucket> = {};

/**
 * Split one quota window's usage by machine when several feed the account, or
 * when one is picked in the source filter, and by model otherwise.
 */
export function getWindowSplit(
  usage: Partial<Pick<WindowAggregation, 'by_model' | 'by_sidecar'>> | null | undefined,
  sidecarId?: string,
): WindowSplit {
  const bySidecar = usage?.by_sidecar ?? EMPTY;
  if (sidecarId) {
    const own = bySidecar[sidecarId];
    return {
      title: 'Current window by source',
      split: own ? { [sidecarId]: own } : EMPTY,
      splitIsSidecar: true,
    };
  }
  if (Object.keys(bySidecar).length > 1) {
    return { title: 'Current window by source', split: bySidecar, splitIsSidecar: true };
  }
  return {
    title: 'Current window by model',
    split: usage?.by_model ?? EMPTY,
    splitIsSidecar: false,
  };
}
