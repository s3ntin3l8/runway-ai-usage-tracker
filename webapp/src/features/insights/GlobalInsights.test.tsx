import { screen } from '@testing-library/react';
import { renderWithProviders } from '@/test/utils';
import type { GlobalStatsResponse } from '@/api/types';
import { GlobalInsights } from './GlobalInsights';

const stats: GlobalStatsResponse = {
  lifetime: {
    tokens_total: 1_000,
    tokens_input: 0,
    tokens_output: 0,
    tokens_cache_read: 0,
    tokens_cache_create: 0,
    tokens_reasoning: 0,
    tokens_cache: 0,
    cost_usd: 0,
    cost_cache: 0,
    msgs: 1,
  },
  sessions: { count: 1, avg_cost: 0, avg_tokens: 0 },
  cache_hit_ratio: 0,
  distinct_models: 1,
  distinct_providers: 1,
  busiest_day: { period_key: '2026-09-11', tokens: 23_690_000 },
  busiest_hour: null,
  generated_at: '2026-10-15T10:00:00Z',
};

describe('GlobalInsights', () => {
  it('keeps the busiest day whole so a narrow tile cannot break it at a hyphen', () => {
    renderWithProviders(<GlobalInsights stats={stats} loading={false} />);
    expect(screen.getByText('2026-09-11')).toHaveClass('whitespace-nowrap');
  });
});
