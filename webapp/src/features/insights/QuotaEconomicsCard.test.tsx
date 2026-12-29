import { screen, waitFor } from '@testing-library/react';
import type { QuotaEconomicsSeries } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { QuotaEconomicsCard } from './QuotaEconomicsCard';
import * as api from '@/api/endpoints';

vi.mock('@/api/endpoints');

const point = (day: number, perPct: number) => ({
  window_end: `2026-05-${String(day).padStart(2, '0')}T00:00:00+00:00`,
  pct_used: 50,
  tokens: perPct * 50,
  tokens_no_cache: perPct * 5,
  tokens_per_pct: perPct,
  tokens_per_pct_no_cache: perPct / 10,
});

const session: QuotaEconomicsSeries = {
  provider_id: 'anthropic',
  account_id: 'dev@example.com',
  window_type: 'session',
  series_model_id: '',
  series_variant: 'default',
  windows: 4,
  coarse: false,
  points: [point(1, 200_000), point(2, 200_000), point(3, 150_000), point(4, 150_000)],
  with_cache: {
    tokens_per_pct: 175_000,
    full_window_tokens: 17_500_000,
    change_pct: -25,
    session_pct_of_week: 12.4,
  },
  without_cache: {
    tokens_per_pct: 17_500,
    full_window_tokens: 1_750_000,
    change_pct: 8,
    session_pct_of_week: 9,
  },
};

const noRate = {
  tokens_per_pct: null,
  full_window_tokens: null,
  change_pct: null,
  session_pct_of_week: null,
};

const scoped: QuotaEconomicsSeries = {
  ...session,
  window_type: 'weekly',
  series_model_id: 'sonnet',
  windows: 1,
  coarse: true,
  points: [point(1, 100_000)],
  with_cache: noRate,
  without_cache: noRate,
};

const response = (series: QuotaEconomicsSeries[]) => ({
  series,
  min_windows: 3,
  generated_at: new Date().toISOString(),
});

describe('QuotaEconomicsCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    vi.mocked(api.fetchQuotaEconomics).mockResolvedValue(response([session, scoped]));
  });

  const render = (days = 30) => renderWithProviders(<QuotaEconomicsCard range={{ days }} />);

  it('shows a row per series with the rate, estimate, trend and change', async () => {
    render();
    expect(await screen.findByText('175K')).toBeInTheDocument();
    expect(screen.getByText('17.50M')).toBeInTheDocument();
    expect(screen.getByText('-25%')).toHaveClass('text-warning');
    expect(screen.getByRole('img', { name: /over 4 windows/ })).toBeInTheDocument();
    expect(screen.getByText(/one full session uses 12% of the week/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Anthropic · session' })).toBeInTheDocument();
  });

  it('explains a series without a rate and marks coarse and per-model ones', async () => {
    render();
    expect(await screen.findByText(/this range has 1\./)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Anthropic · weekly · sonnet' })).toBeInTheDocument();
    expect(screen.getByText('Coarse steps')).toBeInTheDocument();
  });

  it('masks an opaque hash account id', async () => {
    const hash = 'ab'.repeat(32);
    vi.mocked(api.fetchQuotaEconomics).mockResolvedValue(
      response([{ ...session, account_id: hash }]),
    );
    render();
    expect(await screen.findByText(/abababab…abab · 4 windows/)).toBeInTheDocument();
  });

  it('follows the cache switch', async () => {
    localStorage.setItem('runway_exclude_cache', '1');
    render();
    expect(await screen.findByText('17.5K')).toBeInTheDocument();
    expect(screen.getByText('+8%')).toHaveClass('text-ok');
    expect(screen.getByText(/one full session uses 9% of the week/)).toBeInTheDocument();
    expect(screen.queryByText('175K')).not.toBeInTheDocument();
  });

  it('states that the model mix can cause a change', () => {
    render();
    expect(screen.getByText(/from the provider or from your own model mix/)).toBeInTheDocument();
  });

  it('asks for the shared range', async () => {
    render(14);
    await waitFor(() => expect(api.fetchQuotaEconomics).toHaveBeenCalledWith({ days: 14 }));
  });

  it('shows a skeleton while loading', () => {
    vi.mocked(api.fetchQuotaEconomics).mockReturnValue(new Promise(() => {}));
    render();
    expect(document.querySelector('.shimmer-bg')).toBeInTheDocument();
  });

  it('shows an empty state', async () => {
    vi.mocked(api.fetchQuotaEconomics).mockResolvedValue(response([]));
    render();
    expect(await screen.findByText(/No closed quota windows/)).toBeInTheDocument();
  });

  it('shows an error state with a retry', async () => {
    vi.mocked(api.fetchQuotaEconomics).mockRejectedValue(new Error('boom'));
    render();
    expect(await screen.findByText('Could not load this data')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });
});
