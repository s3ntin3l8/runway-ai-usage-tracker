// Shared metric switches and value/axis formatters for the ranking cards.

import type { SegmentedOption } from '@/components/ui/SegmentedControl';
import { formatAxisCost, formatAxisNumber, formatCost, formatTokens } from '@/lib/format';
import type { ProjectMetric, TopMetric } from './queries';

export const TOKENS_COST_OPTIONS: readonly SegmentedOption<TopMetric>[] = [
  { value: 'tokens', label: 'Tokens' },
  { value: 'cost', label: 'Cost' },
];

export const PROJECT_METRIC_OPTIONS: readonly SegmentedOption<ProjectMetric>[] = [
  ...TOKENS_COST_OPTIONS,
  { value: 'sessions', label: 'Sessions' },
];

/** Value and axis formatters shared by the token/cost ranking bars. */
export const RANK_FORMAT: Record<TopMetric, (v: number) => string> = {
  tokens: (v) => formatTokens(v),
  cost: (v) => formatCost(v),
};

export const RANK_AXIS_FORMAT: Record<TopMetric, (v: number) => string> = {
  tokens: formatAxisNumber,
  cost: formatAxisCost,
};
