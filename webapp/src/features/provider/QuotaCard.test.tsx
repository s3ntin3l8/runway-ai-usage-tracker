import { fireEvent, screen, within } from '@testing-library/react';
import type { FleetEntry, ForecastEntry, LimitCard } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { QuotaCard } from './QuotaCard';
import { fleetEntry, forecastEntry, limitCard } from './test-fixtures';

// The chart is a canvas: print which window it was given.
vi.mock('@/components/charts/TrajectoryChart', () => ({
  TrajectoryChart: ({ forecast }: { forecast: ForecastEntry }) => (
    <div data-testid="trajectory">{`${forecast.window_type} ${forecast.variant ?? ''}`.trim()}</div>
  ),
}));

const quota = (window_type: string, pct_used: number, o: Partial<LimitCard> = {}) =>
  limitCard({ window_type, pct_used, ...o });

const account = (first: LimitCard, ...others: LimitCard[]) =>
  fleetEntry({ critical_gauge: first, secondary_limits: others });

const card = (entry: FleetEntry, forecasts: ForecastEntry[] = [], loading = false) => (
  <QuotaCard entry={entry} forecasts={forecasts} loading={loading} />
);
const show = (...args: Parameters<typeof card>) => renderWithProviders(card(...args));

const headline = () => screen.getByRole('heading', { level: 3 });
const tiles = () => screen.queryAllByRole('button');
const figure = (label: string) => screen.getByText(label).nextElementSibling;

const soon = () => new Date(Date.now() + 7_200_000).toISOString();
const weekly = forecastEntry({ window_type: 'weekly', projected_pct: 87, glide_pct: 80 });
const session = () =>
  forecastEntry({
    window_type: 'session',
    status: 'risk',
    projected_pct: 100,
    glide_pct: 36,
    projected_limit_hit_at: soon(),
  });

describe('QuotaCard', () => {
  it('opens on the window with the worst forecast, not the fullest one', () => {
    show(account(quota('weekly', 74), quota('session', 52)), [weekly, session()]);
    expect(headline()).toHaveTextContent('Session');
    expect(screen.getByTestId('trajectory')).toHaveTextContent('session');
    expect(figure('Pace')).toHaveTextContent('16% ahead');
    expect(figure('At the reset')).toHaveTextContent(/^Runs out /);
    expect(figure('At the reset')).toHaveClass('text-critical');
    expect(tiles()).toHaveLength(1);
    expect(tiles()[0]).toHaveAccessibleName(/^Weekly 74% used resets in .* 87% at reset$/);
  });

  it('moves a selected window to the top, with its chart and the focus', () => {
    show(account(quota('weekly', 74), quota('session', 52)), [weekly, session()]);
    fireEvent.click(tiles()[0]);
    expect(headline()).toHaveTextContent('Weekly');
    expect(headline()).toHaveFocus();
    expect(screen.getByTestId('trajectory')).toHaveTextContent('weekly');
    expect(figure('At the reset')).toHaveTextContent('87%');
    expect(tiles()[0]).toHaveAccessibleName(/^Session 52% used/);
    expect(screen.getByRole('status')).toHaveTextContent('Showing Weekly: 74% used, 87% at reset');
  });

  it('keeps the selection over a refetch, and falls back when the window is gone', () => {
    const { rerender } = show(account(quota('weekly', 74), quota('session', 52)), [
      weekly,
      session(),
    ]);
    fireEvent.click(tiles()[0]);
    rerender(card(account(quota('session', 60), quota('weekly', 75)), [weekly, session()]));
    expect(headline()).toHaveTextContent('Weekly');
    expect(screen.getByText('75%')).toBeInTheDocument();
    rerender(card(account(quota('session', 60), quota('monthly', 10)), [session()]));
    expect(headline()).toHaveTextContent('Session');
    // It does not jump back when the window returns.
    rerender(card(account(quota('session', 60), quota('weekly', 75)), [weekly, session()]));
    expect(headline()).toHaveTextContent('Session');
  });

  it('tells pools with the same window apart', () => {
    show(
      account(
        quota('weekly', 71, { variant: 'frontier' }),
        quota('weekly', 33, { variant: 'gemini' }),
      ),
      [
        forecastEntry({ window_type: 'weekly', variant: 'frontier' }),
        forecastEntry({ window_type: 'weekly', variant: 'gemini' }),
      ],
    );
    expect(headline()).toHaveTextContent('Weekly · Frontier');
    fireEvent.click(tiles()[0]);
    expect(headline()).toHaveTextContent('Weekly · Gemini');
    expect(screen.getByTestId('trajectory')).toHaveTextContent('weekly gemini');
  });

  it('shows no tiles for one window, and six for seven', () => {
    const { unmount } = show(account(quota('weekly', 40)));
    expect(tiles()).toHaveLength(0);
    unmount();
    const pools = ['a', 'b', 'c', 'd', 'e', 'f'].map((variant, i) =>
      quota('weekly', i, { variant }),
    );
    show(account(quota('session', 50), ...pools));
    expect(tiles()).toHaveLength(6);
  });

  it('waits for the forecast before it picks one of several windows', () => {
    const { unmount } = show(account(quota('weekly', 74), quota('session', 52)), [], true);
    expect(screen.queryByRole('heading', { level: 3 })).not.toBeInTheDocument();
    unmount();
    // A single window needs no choice.
    show(account(quota('weekly', 74)), [], true);
    expect(headline()).toHaveTextContent('Weekly');
    expect(screen.queryByText('Not enough data')).not.toBeInTheDocument();
  });

  it('says when there is not enough data for a forecast', () => {
    show(account(quota('weekly', 40, { reset_at: null })));
    expect(figure('Pace')).toHaveTextContent('—');
    expect(figure('At the reset')).toHaveTextContent('Not enough data');
    expect(figure('Resets in')).toHaveTextContent('—');
    expect(screen.getByText('No trajectory yet.')).toBeInTheDocument();
    expect(screen.queryByTestId('bar-legend')).not.toBeInTheDocument();
  });

  it.each([
    [40, '10% under'],
    [52, 'On pace'],
  ])('reads the pace of %d%% used', (used, text) => {
    show(account(quota('weekly', used)), [forecastEntry({ glide_pct: 50 })]);
    expect(figure('Pace')).toHaveTextContent(text);
  });

  it('says that a quota which ends at its limit just lasts, and that a full one is used up', () => {
    const { unmount } = show(account(quota('weekly', 60)), [
      forecastEntry({ status: 'warn', projected_pct: 100 }),
    ]);
    expect(figure('At the reset')).toHaveTextContent('Just lasts until reset');
    unmount();
    show(account(quota('weekly', 100)), [
      forecastEntry({ status: 'exhausted', projected_pct: 100 }),
    ]);
    expect(figure('At the reset')).toHaveTextContent('Used up');
  });

  it('does not call a pool used up because of the forecast of another one', () => {
    show(account(quota('weekly', 64, { variant: 'gemini' })), [
      forecastEntry({ variant: 'frontier', status: 'exhausted', projected_pct: 100 }),
    ]);
    expect(figure('At the reset')).not.toHaveTextContent('Used up');
  });

  it('shows what is left when a window has no percentage', () => {
    const left = { pct_used: null, remaining: '12 requests' };
    show(account(quota('session', 80), quota('weekly', 0, left)));
    expect(tiles()[0]).toHaveAccessibleName(/^Weekly 12 requests/);
    fireEvent.click(tiles()[0]);
    expect(screen.getByText('12 requests')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Showing Weekly: 12 requests');
  });

  it('copes with a window that reports neither', () => {
    show(
      account(quota('session', 80), quota('weekly', 0, { pct_used: null, remaining: undefined })),
    );
    expect(tiles()[0]).toHaveAccessibleName(/^Weekly —/);
    fireEvent.click(tiles()[0]);
    expect(screen.getByRole('status')).toHaveTextContent('Showing Weekly: unknown');
  });

  it('explains the hatch alone when there is no even pace to mark', () => {
    show(account(quota('weekly', 40)), [forecastEntry({ glide_pct: null, projected_pct: 70 })]);
    expect(screen.getByTestId('bar-legend')).toHaveTextContent(/^expected by reset$/);
  });

  it('keeps the dollar breakdown and the untracked spend', () => {
    const money = { unit_type: 'currency', detail: '$5.00 of $20.00 used', untracked_spend_usd: 3 };
    show(account(quota('session', 80), quota('weekly', 25, money)));
    expect(tiles()[0]).toHaveAccessibleName(/^Weekly 25% used, \$5\.00 of \$20\.00 used/);
    expect(within(tiles()[0]).getByText(/not from tracked clients/)).toBeInTheDocument();
    fireEvent.click(tiles()[0]);
    expect(screen.getByLabelText('25% — $5.00 of $20.00 used')).toHaveAttribute(
      'title',
      '$5.00 of $20.00 used',
    );
  });

  it.each([
    [{ stale: true }, 'Collection failing — showing cached data'],
    [{ collection_failing: true }, 'Collection failing — showing cached data'],
    [
      { stale: true, detail: '⚠ Collection failing (login expired — waiting) — 40% used' },
      'Collection failing — login expired — waiting. Showing cached data',
    ],
  ])('marks a stale window in both views: %o', (o, title) => {
    show(account(quota('weekly', 40, o), quota('session', 30, o)));
    const badges = screen.getAllByText('Stale');
    expect(badges).toHaveLength(2);
    for (const badge of badges) expect(badge).toHaveAttribute('title', title);
  });

  it('says so instead of drawing an empty chart when a forecast has no samples', () => {
    show(account(quota('session', 0)), [
      forecastEntry({ window_type: 'session', status: 'insufficient_data', series: undefined }),
    ]);
    expect(screen.getByText('No trajectory yet.')).toBeInTheDocument();
    expect(screen.queryByTestId('trajectory')).not.toBeInTheDocument();
  });
});
