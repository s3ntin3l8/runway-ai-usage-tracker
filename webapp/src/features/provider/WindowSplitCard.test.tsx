import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import * as api from '@/api/endpoints';
import type { FleetEntry, LimitCard } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { QuotaCard } from './QuotaCard';
import { WindowSplitCard } from './WindowSplitCard';
import { cumulativeResponse, fleetEntry, limitCard } from './test-fixtures';

vi.mock('@/api/endpoints');
vi.mock('@/components/charts/ModelDonut', () => ({
  ModelDonut: ({ byModel }: { byModel: Record<string, unknown> }) => (
    <div data-testid="split" data-keys={Object.keys(byModel).join('|')} />
  ),
}));

const weekly = limitCard({ window_type: 'weekly', pct_used: 60, reset_at: '2026-06-08T12:00:00Z' });
const session = limitCard({
  window_type: 'session',
  pct_used: 20,
  reset_at: '2026-06-03T10:00:00Z',
});

const account = (...others: LimitCard[]) =>
  fleetEntry({
    critical_gauge: weekly,
    secondary_limits: others,
    window_aggregations: {
      longest: {
        window_type: 'weekly',
        window_start: '2026-06-01T12:00:00Z',
        window_end: '2026-06-08T12:00:00Z',
        token_usage: {},
        by_model: { 'weekly-model': { tokens_input: 100 } },
        by_sidecar: {},
      },
    },
  });

const page = (entry: FleetEntry, loading = false) => (
  <QuotaCard entry={entry} forecasts={[]} loading={loading}>
    {(card, siblings) => (
      <WindowSplitCard entry={entry} card={card} siblings={siblings} excludeCache={false} />
    )}
  </QuotaCard>
);

const keys = () => screen.getByTestId('split').getAttribute('data-keys');
const select = (name: RegExp) => fireEvent.click(screen.getByRole('button', { name }));

describe('WindowSplitCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [] });
    const response = cumulativeResponse({ current_month_key: 'range' });
    response.cumulative[0].range = { by_model: { 'session-model': { tokens_input: 5 } } };
    vi.mocked(api.fetchCumulative).mockResolvedValue(response);
  });

  it('follows the window selected in the quota card', async () => {
    renderWithProviders(page(account(session)));
    // The longest window came with the page, so it needs no request.
    expect(keys()).toBe('weekly-model');
    expect(screen.getByText('Weekly window')).toBeInTheDocument();
    expect(api.fetchCumulative).not.toHaveBeenCalled();

    select(/^Session/);
    await waitFor(() => expect(keys()).toBe('session-model'));
    expect(screen.getByText('Session window')).toBeInTheDocument();
    expect(api.fetchCumulative).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        since: '2026-06-03T05:00:00.000Z',
        until: '2026-06-03T10:00:00.000Z',
      }),
    );

    select(/^Weekly/);
    expect(keys()).toBe('weekly-model');
  });

  it('says that a pool is shown with the usage of all models', () => {
    const pools = account({ ...weekly, pct_used: 10, variant: 'gemini' });
    pools.critical_gauge = { ...weekly, variant: 'frontier' };
    renderWithProviders(page(pools));
    expect(screen.getByText('Weekly · Frontier window, all models')).toBeInTheDocument();
  });

  it('does not guess when the window has no reset time', () => {
    renderWithProviders(page(account({ ...session, reset_at: null })));
    select(/^Session/);
    expect(screen.getByText('No start time known for this window.')).toBeInTheDocument();
    expect(screen.queryByTestId('split')).not.toBeInTheDocument();
    expect(api.fetchCumulative).not.toHaveBeenCalled();
  });

  it('tells no usage and a failed request apart', async () => {
    vi.mocked(api.fetchCumulative).mockResolvedValue(
      cumulativeResponse({ current_month_key: 'range', cumulative: [] }),
    );
    const { unmount } = renderWithProviders(page(account(session)));
    select(/^Session/);
    expect(await screen.findByText('No activity in the current window.')).toBeInTheDocument();
    unmount();

    vi.mocked(api.fetchCumulative).mockRejectedValue(new Error('down'));
    renderWithProviders(page(account(session)));
    select(/^Session/);
    expect(await screen.findByText('Could not load the usage in this window.')).toBeInTheDocument();
  });

  it('waits until it is clear which window comes first', () => {
    const { container } = renderWithProviders(page(account(session), true));
    expect(within(container).queryByTestId('split')).not.toBeInTheDocument();
    expect(api.fetchCumulative).not.toHaveBeenCalled();
  });
});
