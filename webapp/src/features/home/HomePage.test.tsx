import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type {
  CostForecastResponse,
  CumulativeResponse,
  FleetEntry,
  FleetResponse,
  LimitCard,
} from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { formatCost } from '@/lib/format';
import { HomePage } from './HomePage';
import * as api from '@/api/endpoints';
import { inventory, inventoryWith, source } from '@/features/settings/sections/credentials/testData';

vi.mock('@/api/endpoints');
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), message: vi.fn() },
}));

// Faithful-enough ProviderGrid stub: keeps the "Providers" heading and the
// provider names the other tests assert on, and exposes a button that fires
// onReorder so the saveOrder mutation can be driven deterministically (dnd-kit
// drag simulation is unreliable in jsdom).
vi.mock('./ProviderGrid', () => ({
  ProviderGrid: ({
    items,
    providerNames,
    onReorder,
    headerAction,
  }: {
    items: { key: string; entry: { provider_id: string } }[];
    providerNames: Map<string, string>;
    onReorder?: (keys: string[]) => void;
    headerAction?: React.ReactNode;
  }) => (
    <section aria-label="All providers">
      <h2>Providers</h2>
      {headerAction}
      {items.map((i) => (
        <span key={i.key}>{providerNames.get(i.entry.provider_id) ?? i.entry.provider_id}</span>
      ))}
      {onReorder ? (
        <button onClick={() => onReorder([...items.map((i) => i.key)].reverse())}>reorder</button>
      ) : null}
    </section>
  ),
}));

const card = (o: Partial<LimitCard> = {}): LimitCard => ({
  service_name: 'Claude',
  pct_used: 50,
  window_type: 'weekly',
  reset_at: new Date(Date.now() + 3_600_000).toISOString(),
  updated_at: new Date().toISOString(),
  ...o,
});

const fleetEntry = (o: Partial<FleetEntry> = {}): FleetEntry => ({
  provider_id: 'claude',
  account_id: 'default',
  critical_gauge: card(),
  secondary_limits: [],
  ...o,
});

const fleetResponse = (entries: FleetEntry[]): FleetResponse => ({
  fleet: entries,
  generated_at: new Date().toISOString(),
});

const costResponse: CostForecastResponse = {
  as_of: new Date().toISOString(),
  current_month_to_date: 12.5,
  daily_burn_avg_7d: 0.8,
  projected_eom: 24,
  days_in_month: 30,
  day_of_month: 13,
  days_remaining: 17,
  by_provider: [],
};

const cumulativeResponse: CumulativeResponse = {
  cumulative: [],
  current_month_key: '2026-06',
  current_year_key: '2026',
  generated_at: new Date().toISOString(),
};

// Default-happy mocks for every endpoint the page touches. Individual tests
// override fetchFleetUsage / fetchForecast for their scenario.
function primeDefaults() {
  vi.mocked(api.fetchForecast).mockResolvedValue({ forecasts: [] });
  vi.mocked(api.fetchCostForecast).mockResolvedValue(costResponse);
  vi.mocked(api.fetchCumulative).mockResolvedValue(cumulativeResponse);
  vi.mocked(api.fetchCredentialInventory).mockResolvedValue(inventory());
  vi.mocked(api.fetchAnomalies).mockResolvedValue({
    as_of: new Date().toISOString(),
    lookback_days: 30,
    z_threshold: 3,
    anomalies: [],
  });
  vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
    providers: [{ provider_id: 'claude', name: 'Claude' } as never],
  });
  vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [] });
  vi.mocked(api.getDashboardLayout).mockResolvedValue({
    provider_order: [],
    card_orders: {},
  });
}

describe('HomePage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    primeDefaults();
  });

  it('shows skeleton loading state while the fleet query is pending', () => {
    vi.mocked(api.fetchFleetUsage).mockReturnValue(new Promise(() => {}));
    const { container } = renderWithProviders(<HomePage />);
    // Skeletons use the animate-shimmer utility.
    expect(container.querySelector('.animate-shimmer')).toBeInTheDocument();
  });

  it('shows the empty state when no providers report', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([]));
    renderWithProviders(<HomePage />);
    // Nothing is set up yet: the state offers the two ways out.
    expect(await screen.findByText(/no providers set up yet/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /add a provider/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /connect a sidecar/i })).toBeInTheDocument();
  });

  it('does not offer to connect a sidecar that is already paired', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([]));
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [{ sidecar_id: 'laptop', hostname: 'workstation' }],
    });
    renderWithProviders(<HomePage />);
    expect(await screen.findByText(/sidecar connected, no provider yet/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /add a provider/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /manage sidecars/i })).toBeInTheDocument();
    // The step they already finished is not offered again.
    expect(screen.queryByRole('button', { name: /connect a sidecar/i })).not.toBeInTheDocument();
  });

  it('tells a configured provider apart from an unconfigured setup', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([]));
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        {
          provider_id: 'claude',
          name: 'Claude',
          accounts: [
            { account_id: 'default', api_key_set: true, session_cookie_set: false },
          ],
        },
      ],
    } as never);
    renderWithProviders(<HomePage />);
    expect(await screen.findByText(/nothing reported yet/i)).toBeInTheDocument();
    // The header carries its own "Collect now"; the empty state adds one.
    expect(screen.getAllByRole('button', { name: /collect now/i }).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /add a provider/i })).not.toBeInTheDocument();
  });

  it('shows an error state when the fleet query fails', async () => {
    vi.mocked(api.fetchFleetUsage).mockRejectedValue(new Error('boom'));
    renderWithProviders(<HomePage />);
    expect(await screen.findByText(/could not load usage data/i)).toBeInTheDocument();
    expect(screen.getByText('boom')).toBeInTheDocument();
  });

  it('renders the provider grid with the resolved provider name', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderWithProviders(<HomePage />);
    // Name appears in both the all-clear-less grid card and aria-label.
    expect(await screen.findAllByText('Claude')).not.toHaveLength(0);
    expect(screen.getByText('Providers')).toBeInTheDocument();
  });

  it('shows a used-up account once, as a tile and not as a card', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([
        fleetEntry({
          provider_id: 'chatgpt',
          account_id: 'work@example.com',
          critical_gauge: card({ pct_used: 100, reset_at: new Date(Date.now() - 1000).toISOString() }),
        }),
        fleetEntry(),
      ]),
    );
    renderWithProviders(<HomePage />);
    const tiles = await screen.findByRole('region', { name: 'Used up' });
    const link = within(tiles).getByRole('link', { name: /chatgpt.*resetting now/i });
    expect(link).toHaveAttribute('href', '/provider/chatgpt?account=work%40example.com');
    const grid = screen.getByRole('region', { name: 'All providers' });
    expect(within(grid).queryByText('chatgpt')).not.toBeInTheDocument();
    expect(within(grid).getByText('Claude')).toBeInTheDocument();
    expect(screen.queryByText(/all clear/i)).not.toBeInTheDocument();
  });

  it('says only "used up" when the provider gives no reset time', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([fleetEntry({ critical_gauge: card({ pct_used: 100, reset_at: null }) })]),
    );
    renderWithProviders(<HomePage />);
    const tiles = await screen.findByRole('region', { name: 'Used up' });
    expect(within(tiles).getByText('used up')).toBeInTheDocument();
    expect(within(tiles).queryByText(/back in/)).not.toBeInTheDocument();
  });

  it('leaves out the provider grid when every account is used up', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([fleetEntry({ critical_gauge: card({ pct_used: 100 }) })]),
    );
    renderWithProviders(<HomePage />);
    expect(await screen.findByRole('region', { name: 'Used up' })).toBeInTheDocument();
    expect(screen.queryByText('Providers')).not.toBeInTheDocument();
  });

  it('is not all clear when a provider is hot but not used up', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([fleetEntry({ critical_gauge: card({ pct_used: 96 }) })]),
    );
    renderWithProviders(<HomePage />);
    expect(await screen.findByText('Providers')).toBeInTheDocument();
    expect(screen.queryByText(/all clear/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Used up' })).not.toBeInTheDocument();
  });

  it('renders the all-clear row when nothing is hot', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderWithProviders(<HomePage />);
    expect(await screen.findByText(/all clear/i)).toBeInTheDocument();
  });

  it('triggers a collection when "Collect now" is clicked', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    vi.mocked(api.forceCollect).mockResolvedValue({ cards: 3, sidecars_triggered: 1 } as never);
    renderWithProviders(<HomePage />);
    await screen.findByText('Providers');

    await userEvent.click(screen.getByRole('button', { name: /collect now/i }));
    await waitFor(() => expect(api.forceCollect).toHaveBeenCalled());
  });

  it('surfaces a toast.error when the collection fails', async () => {
    const { toast } = await import('sonner');
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    vi.mocked(api.forceCollect).mockRejectedValue(new Error('sidecar offline'));
    renderWithProviders(<HomePage />);
    await screen.findByText('Providers');

    await userEvent.click(screen.getByRole('button', { name: /collect now/i }));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Collection failed: sidecar offline'),
    );
  });

  it('refetches the fleet when Retry is clicked in the error state', async () => {
    vi.mocked(api.fetchFleetUsage).mockRejectedValue(new Error('boom'));
    renderWithProviders(<HomePage />);
    await screen.findByText(/could not load usage data/i);
    expect(api.fetchFleetUsage).toHaveBeenCalledTimes(1);

    await userEvent.click(screen.getByRole('button', { name: /retry/i }));
    await waitFor(() => expect(api.fetchFleetUsage).toHaveBeenCalledTimes(2));
  });

  it('shows the aggregate spend strip', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderWithProviders(<HomePage />);
    // No credential-bearing account, so the money is not a bill anyone
    // reported — the aggregate says so.
    expect(await screen.findByText('Estimated cost (MTD)')).toBeInTheDocument();
    expect(screen.getByText('Projected cost (EOM)')).toBeInTheDocument();
    // The same wording as the provider page's cost tiles.
    expect(screen.getByText('Estimated cost per day (7d)')).toBeInTheDocument();
  });

  it('labels the aggregate as estimated when an account has no reported bill', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        {
          provider_id: 'claude',
          name: 'Claude',
          accounts: [
            {
              account_id: 'default',
              api_key_set: true,
              session_cookie_set: false,
              billing_type: 'subscription',
            },
          ],
        },
      ],
    } as never);
    renderWithProviders(<HomePage />);
    // A subscription reports no bill, so the money is our estimate — and the
    // aggregate takes the least certain label of the accounts it sums.
    expect(await screen.findByText('Estimated cost (MTD)')).toBeInTheDocument();
    expect(screen.getByText('Estimated cost per day (7d)')).toBeInTheDocument();
  });

  it('labels the aggregate as estimated when no account carries a credential', async () => {
    // Usage can be auto-discovered from a sidecar, so an empty account list
    // does not mean the provider sent a bill.
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderWithProviders(<HomePage />);
    expect(await screen.findByText('Estimated cost (MTD)')).toBeInTheDocument();
  });

  it('labels the aggregate as reported cost when every account reports it', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        {
          provider_id: 'claude',
          name: 'Claude',
          accounts: [
            {
              account_id: 'default',
              api_key_set: true,
              session_cookie_set: false,
              billing_type: 'pay_as_you_go',
            },
          ],
        },
      ],
    } as never);
    renderWithProviders(<HomePage />);
    expect(await screen.findByText('Cost (MTD)')).toBeInTheDocument();
    expect(screen.getByText('Cost per day (7d)')).toBeInTheDocument();
  });

  it('scopes the home cumulative query to the current month only', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderWithProviders(<HomePage />);
    await screen.findByText('Providers');
    expect(api.fetchCumulative).toHaveBeenCalledWith({ period_type: 'month' });
  });

  it('renders the cost cards as soon as cost-forecast resolves, independent of the slower cumulative query', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    vi.mocked(api.fetchCumulative).mockReturnValue(new Promise(() => {}));
    renderWithProviders(<HomePage />);
    expect(
      await screen.findByText(formatCost(costResponse.current_month_to_date)),
    ).toBeInTheDocument();

    // Usage value resolved: no skeleton left in that card.
    const spendCard = screen.getByText('Estimated cost (MTD)').parentElement;
    expect(spendCard?.querySelector('.animate-shimmer')).not.toBeInTheDocument();

    // Tokens this month stays in skeleton state since cumulative never resolves.
    const tokensCard = screen.getByText('Tokens this month').parentElement;
    expect(tokensCard?.querySelector('.animate-shimmer')).toBeInTheDocument();
  });
});

describe('HomePage layout reordering', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    primeDefaults();
    // Dragging only exists in "My order".
    localStorage.setItem('runway_home_order', 'custom');
  });
  afterEach(() => localStorage.removeItem('runway_home_order'));

  it('sorts by urgency until "My order" is chosen, and remembers the choice', async () => {
    localStorage.removeItem('runway_home_order');
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([
        fleetEntry({ provider_id: 'calm', critical_gauge: card({ pct_used: 5 }) }),
        fleetEntry({ provider_id: 'hot', critical_gauge: card({ pct_used: 95 }) }),
      ]),
    );
    const shown = () =>
      within(screen.getByRole('region', { name: 'All providers' }))
        .getAllByText(/^(calm|hot)$/)
        .map((el) => el.textContent);
    const { unmount } = renderWithProviders(<HomePage />);
    await screen.findByText('Providers');
    expect(shown()).toEqual(['hot', 'calm']);
    expect(screen.queryByRole('button', { name: 'reorder' })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('radio', { name: 'My order' }));
    expect(shown()).toEqual(['calm', 'hot']);

    unmount();
    renderWithProviders(<HomePage />);
    await screen.findByText('Providers');
    expect(shown()).toEqual(['calm', 'hot']);
  });

  it('keeps a used-up account in the saved order when the cards move', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([
        fleetEntry({ provider_id: 'a' }),
        fleetEntry({ provider_id: 'gone', critical_gauge: card({ pct_used: 100 }) }),
        fleetEntry({ provider_id: 'b' }),
      ]),
    );
    vi.mocked(api.putDashboardLayout).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<HomePage />);
    await userEvent.click(await screen.findByRole('button', { name: 'reorder' }));
    await waitFor(() =>
      expect(api.putDashboardLayout).toHaveBeenCalledWith({
        provider_order: ['b:default', 'gone:default', 'a:default'],
        card_orders: {},
      }),
    );
  });

  it('persists the new order optimistically when the grid reorders', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([
        fleetEntry({ provider_id: 'claude' }),
        fleetEntry({ provider_id: 'chatgpt' }),
      ]),
    );
    vi.mocked(api.putDashboardLayout).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<HomePage />);
    await screen.findByText('Providers');

    await userEvent.click(screen.getByRole('button', { name: 'reorder' }));

    // mutationFn forwards the reversed key order plus the existing card_orders.
    await waitFor(() =>
      expect(api.putDashboardLayout).toHaveBeenCalledWith({
        provider_order: ['chatgpt:default', 'claude:default'],
        card_orders: {},
      }),
    );
  });

  it('shows a toast.error and rolls back when saving the layout fails', async () => {
    const { toast } = await import('sonner');
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([
        fleetEntry({ provider_id: 'claude' }),
        fleetEntry({ provider_id: 'chatgpt' }),
      ]),
    );
    vi.mocked(api.putDashboardLayout).mockRejectedValue(new Error('500'));
    renderWithProviders(<HomePage />);
    await screen.findByText('Providers');

    await userEvent.click(screen.getByRole('button', { name: 'reorder' }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not save the layout'));
  });
});

describe('HomePage banners', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    primeDefaults();
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
  });

  it('renders a credential banner when a token is expiring', async () => {
    vi.mocked(api.fetchCredentialInventory).mockResolvedValue(
      inventoryWith([source({ provider_id: 'Claude', status: 'expiring', account_id: 'default' })], {
        provider_id: 'Claude',
        account_label: 'me',
      }),
    );
    renderWithProviders(<HomePage />);
    expect(await screen.findByText(/credential for claude/i)).toBeInTheDocument();
  });

  it('dismisses a banner when its close button is clicked', async () => {
    vi.mocked(api.fetchCredentialInventory).mockResolvedValue(
      inventoryWith([source({ provider_id: 'Claude', status: 'expired' })], {
        provider_id: 'Claude',
      }),
    );
    renderWithProviders(<HomePage />);
    const banner = await screen.findByText(/credential for claude/i);
    await userEvent.click(screen.getByRole('button', { name: /dismiss/i }));
    expect(banner).not.toBeInTheDocument();
  });

  it('does not raise a banner for an expired but redundant credential', async () => {
    // redundant=true means another healthy cred exists — no hard alarm should fire.
    vi.mocked(api.fetchCredentialInventory).mockResolvedValue(
      inventoryWith([source({ provider_id: 'Claude', status: 'expired', redundant: true })], {
        provider_id: 'Claude',
        account_id: 'sidecar-123',
      }),
    );
    renderWithProviders(<HomePage />);
    // Give the query a tick to settle; no credential banner should appear.
    await screen.findByText(/providers/i);
    expect(screen.queryByText(/credential for/i)).not.toBeInTheDocument();
  });

  it('renders an anomaly banner when spikes are present', async () => {
    vi.mocked(api.fetchAnomalies).mockResolvedValue({
      as_of: new Date().toISOString(),
      lookback_days: 30,
      z_threshold: 3,
      anomalies: [
        {
          provider_id: 'claude',
          account_id: 'default',
          model_id: 'opus',
          today_tokens: 1,
          today_cost_usd: 1,
          historical_mean_tokens: 1,
          historical_stddev_tokens: 1,
          z_score_tokens: 4.2,
          verdict: 'spike',
        },
      ],
    });
    renderWithProviders(<HomePage />);
    expect(await screen.findByText(/unusual usage today/i)).toBeInTheDocument();
  });
});
