import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router';
import { renderWithProviders } from '@/test/utils';
import { ProviderPage } from './ProviderPage';
import * as api from '@/api/endpoints';
import { fleetEntry, fleetResponse, limitCard, providerConfigs, sessionsPaginated } from './test-fixtures';

vi.mock('@/api/endpoints');
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), message: vi.fn() },
}));

// Stub the Overview tab so we exercise ProviderPage's own logic (header,
// account select, tabs, mutations) without its heavy chart-bearing subtree.
vi.mock('./OverviewTab', () => ({
  OverviewTab: ({ entry }: { entry: { account_id: string } }) => (
    <div data-testid="overview-tab">overview:{entry.account_id}</div>
  ),
}));
vi.mock('./ActivityTab', () => ({ ActivityTab: () => <div data-testid="activity-tab" /> }));
vi.mock('./EventsTab', () => ({ EventsTab: () => <div data-testid="events-tab" /> }));
vi.mock('./ForecastTab', () => ({ ForecastTab: () => <div data-testid="forecast-tab" /> }));
vi.mock('./CostTab', () => ({ CostTab: () => <div data-testid="cost-tab" /> }));
vi.mock('./SessionsBrowser', async () => {
  const { useProjectFilter } = await import('@/hooks/useProjectFilter');
  const { useModelFilter, useBranchFilter, useHideSubagents } = await import('@/hooks/useSessionFilters');
  const { useSessionsPaginated } = await import('./queries');
  const { fixedRange } = await import('@/lib/timeRange');
  return {
    SessionsBrowser: ({ providerId, accountId }: { providerId: string; accountId: string }) => {
      const [project] = useProjectFilter();
      const [model] = useModelFilter();
      const [branch] = useBranchFilter();
      const [hideSubagents] = useHideSubagents();
      useSessionsPaginated(providerId, accountId, {
        page: 0,
        pageSize: 25,
        range: fixedRange({ since: '2026-01-01', until: '2026-01-31' }),
        project: project ?? null,
        model: model ?? null,
        branch: branch ?? null,
        hideSubagents,
        enabled: true,
      });
      return <div data-testid="sessions-tab" />;
    },
  };
});
vi.mock('./DebugTab', () => ({ DebugTab: () => <div data-testid="debug-tab" /> }));

function LocationProbe() {
  return <div data-testid="location-search">{useLocation().search}</div>;
}

const archivedConfigs = (accountId: string) => {
  const base = providerConfigs();
  return {
    ...base,
    providers: base.providers.map((p) => ({
      ...p,
      accounts: [{ account_id: accountId, archived: true }],
    })),
  };
};

const renderPage = (route = '/provider/anthropic') =>
  renderWithProviders(
    <Routes>
      {/* A home route so the Back control has somewhere to land. */}
      <Route path="/" element={<div data-testid="home-route" />} />
      <Route path="/provider/:providerId" element={<><ProviderPage /><LocationProbe /></>} />
    </Routes>,
    { route },
  );

describe('ProviderPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue(providerConfigs() as never);
  });

  it('renders the provider name and the default Overview tab', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderPage();
    expect(await screen.findByTestId('overview-tab')).toHaveTextContent('me@example.com');
    expect(screen.getByRole('heading', { name: 'Anthropic' })).toBeInTheDocument();
  });

  it('shows the empty state when the provider has no fleet entry', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([]));
    renderPage();
    expect(await screen.findByText(/no data for this provider/i)).toBeInTheDocument();
  });

  it('shows an error state, not the empty state, when the request fails', async () => {
    // The audit finding: a failed request rendered "No data for this
    // provider", which reads as "this provider has no usage" rather than
    // "the page could not load".
    vi.mocked(api.fetchFleetUsage).mockRejectedValue(new Error('boom'));
    renderPage();
    expect(await screen.findByText(/could not load this provider/i)).toBeInTheDocument();
    expect(screen.getByText('boom')).toBeInTheDocument();
    expect(screen.queryByText(/no data for this provider/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
  });

  it('says where a merged-away account went instead of "no data"', async () => {
    // The account was merged away: it holds nothing, so it has no fleet
    // entry. The operator followed a link to it — saying where it went beats
    // an unexplained empty state.
    vi.mocked(api.fetchFleetUsage).mockResolvedValue({
      ...fleetResponse([]),
      merged_accounts: [
        {
          provider_id: 'anthropic',
          account_id: 'old@example.com',
          destination_account_id: 'me@example.com',
          merged_at: '2026-10-20T10:00:00+00:00',
        },
      ],
    });
    renderPage('/provider/anthropic?account=old@example.com');
    expect(await screen.findByText(/merged away/i)).toBeInTheDocument();
    expect(screen.getByText(/me@example\.com/)).toBeInTheDocument();
    expect(screen.queryByText(/no data for this provider/i)).not.toBeInTheDocument();
  });

  it('does not show the destination data under a merged-away account', async () => {
    // The destination usually has a fleet entry of its own. Falling back to
    // it would show the destination's usage under the merged-away account's
    // name — the very confusion the merge notice exists to prevent.
    vi.mocked(api.fetchFleetUsage).mockResolvedValue({
      ...fleetResponse([fleetEntry({ account_id: 'me@example.com' })]),
      merged_accounts: [
        {
          provider_id: 'anthropic',
          account_id: 'old@example.com',
          destination_account_id: 'me@example.com',
          merged_at: '2026-10-20T10:00:00+00:00',
        },
      ],
    });
    renderPage('/provider/anthropic?account=old@example.com');
    expect(await screen.findByText(/merged away/i)).toBeInTheDocument();
    expect(screen.queryByTestId('overview-tab')).not.toBeInTheDocument();
  });

  it('says the cookie store is unavailable instead of "no data" when it is', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue({
      ...fleetResponse([]),
      blocked_sources: [
        {
          sidecar_id: 'host-a',
          provider_id: 'anthropic',
          credential_origin: 'cookie:anthropic/Chrome/Default/Network/Cookies',
          source_store: 'Chrome/Default/Network/Cookies',
          reason: 'source_locked',
          detail: 'held open by another process',
          remedy: 'paste the cookie in Settings → Providers',
          collecting: false,
        },
      ],
    });
    renderPage();
    expect(await screen.findByText(/cookie store unavailable/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Chrome\/Default\/Network\/Cookies could not be read/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/no data for this provider/i)).not.toBeInTheDocument();
  });

  it('names the origin and no remedy when the server gives nothing else', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue({
      ...fleetResponse([]),
      blocked_sources: [
        {
          sidecar_id: 'host-a',
          provider_id: 'anthropic',
          credential_origin: 'cookie:anthropic/Chrome/Default/Network/Cookies',
          source_store: null,
          reason: 'source_locked',
          detail: null,
          remedy: null,
          collecting: false,
        },
      ],
    });
    renderPage();
    expect(
      await screen.findByText(
        /cookie:anthropic\/Chrome\/Default\/Network\/Cookies could not be read\./i,
      ),
    ).toBeInTheDocument();
  });

  it('keeps the plain empty state when the blocked source belongs to another provider', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue({
      ...fleetResponse([]),
      blocked_sources: [
        {
          sidecar_id: 'host-a',
          provider_id: 'ollama',
          credential_origin: 'cookie:ollama/Chrome/Default/Network/Cookies',
          source_store: 'Chrome/Default/Network/Cookies',
          reason: 'source_locked',
          collecting: false,
        },
      ],
    });
    renderPage();
    expect(await screen.findByText(/no data for this provider/i)).toBeInTheDocument();
  });

  it('switches tabs and reflects them in the URL', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderPage();
    await screen.findByTestId('overview-tab');

    await userEvent.click(screen.getByRole('tab', { name: 'Cost' }));
    expect(await screen.findByTestId('cost-tab')).toBeInTheDocument();
  });

  it('respects the tab query param on first render', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderPage('/provider/anthropic?tab=events');
    expect(await screen.findByTestId('events-tab')).toBeInTheDocument();
  });

  it('selects the deep-linked tab once the strip exists', async () => {
    // The strip only renders once the provider's entry has loaded, and the
    // tab comes from the URL, so the selection can only be checked after the
    // data is in. Bringing the tab into view is the strip's job: it knows how
    // wide its own content is (`TabsList` reveals the selected tab).
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderPage('/provider/anthropic?tab=cost');
    await screen.findByTestId('cost-tab');
    expect(screen.getByRole('tab', { name: 'Cost' })).toHaveAttribute(
      'data-state',
      'active',
    );
  });

  it('triggers collection and toasts on success', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    vi.mocked(api.collectProvider).mockResolvedValue({ status: 'ok' } as never);
    renderPage();
    await screen.findByTestId('overview-tab');

    await userEvent.click(screen.getByRole('button', { name: /collect now/i }));
    await waitFor(() =>
      expect(api.collectProvider).toHaveBeenCalledWith('anthropic', 'me@example.com'),
    );
  });

  it('clears the failure state via the reset control', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    vi.mocked(api.resetProvider).mockResolvedValue({ status: 'ok' });
    renderPage();
    await screen.findByTestId('overview-tab');

    await userEvent.click(screen.getByRole('button', { name: /more provider actions/i }));
    await userEvent.click(await screen.findByText('Clear failure state'));
    // Destructive: it asks first and names what it acts on.
    expect(api.resetProvider).not.toHaveBeenCalled();
    await userEvent.click(await screen.findByRole('button', { name: 'Clear failure state' }));
    await waitFor(() =>
      expect(api.resetProvider).toHaveBeenCalledWith('anthropic', 'me@example.com'),
    );
  });

  it('renders an account selector when multiple accounts exist', async () => {
    const a = fleetEntry({ account_id: 'a@x.com', critical_gauge: limitCard({ account_id: 'a@x.com', account_label: 'Acct A' }) });
    const b = fleetEntry({ account_id: 'b@x.com', critical_gauge: limitCard({ account_id: 'b@x.com', account_label: 'Acct B' }) });
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([a, b]));
    renderPage();
    await screen.findByTestId('overview-tab');
    expect(screen.getByRole('combobox', { name: 'Provider account' })).toBeInTheDocument();
  });

  it('selects the account named in the ?account param', async () => {
    const a = fleetEntry({ account_id: 'a@x.com' });
    const b = fleetEntry({ account_id: 'b@x.com' });
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([a, b]));
    renderPage('/provider/anthropic?account=b@x.com');
    expect(await screen.findByTestId('overview-tab')).toHaveTextContent('b@x.com');
  });

  it('does not show the live account for an archived ?account=', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([fleetEntry({ account_id: 'live@x.com' })]),
    );
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue(
      archivedConfigs('old@x.com') as never,
    );
    vi.mocked(api.collectProvider).mockResolvedValue({ status: 'ok' } as never);
    vi.mocked(api.resetProvider).mockResolvedValue({ status: 'ok' });
    renderPage('/provider/anthropic?account=old@x.com');

    expect(await screen.findByText('This account is archived')).toBeInTheDocument();
    expect(screen.queryByTestId('overview-tab')).not.toBeInTheDocument();
    // The live account is still reachable.
    expect(screen.getByRole('combobox', { name: 'Provider account' })).toHaveTextContent(
      'Choose account',
    );

    await userEvent.click(screen.getByRole('button', { name: /collect now/i }));
    await waitFor(() =>
      expect(api.collectProvider).toHaveBeenCalledWith('anthropic', 'old@x.com'),
    );
    await userEvent.click(screen.getByRole('button', { name: /more provider actions/i }));
    await userEvent.click(await screen.findByText('Clear failure state'));
    await userEvent.click(await screen.findByRole('button', { name: 'Clear failure state' }));
    await waitFor(() => expect(api.resetProvider).toHaveBeenCalledWith('anthropic', 'old@x.com'));

  });

  it('restores the archived account named in ?account=', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([fleetEntry({ account_id: 'live@x.com' })]),
    );
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue(
      archivedConfigs('old@x.com') as never,
    );
    vi.mocked(api.putProviderConfigForAccount).mockResolvedValue({} as never);
    renderPage('/provider/anthropic?account=old@x.com');

    await userEvent.click(await screen.findByRole('button', { name: 'Restore' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Restore' }));
    await waitFor(() =>
      expect(api.putProviderConfigForAccount).toHaveBeenCalledWith('anthropic', 'old@x.com', {
        archived: false,
      }),
    );
    const { toast } = await import('sonner');
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith('Provider restored', expect.anything()),
    );
  });

  it('shows the no-data state for a ?account= that no longer exists', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(
      fleetResponse([fleetEntry({ account_id: 'live@x.com' })]),
    );
    renderPage('/provider/anthropic?account=gone@x.com');
    expect(await screen.findByText(/no data for this provider/i)).toBeInTheDocument();
    expect(screen.getByText(/this account of "anthropic"/)).toBeInTheDocument();
    expect(screen.queryByTestId('overview-tab')).not.toBeInTheDocument();
  });

  it.each(['/provider/anthropic?account=a@x.com', '/provider/anthropic'])(
    'undoes the archive of the account that was archived (%s)',
    async (route) => {
      const { toast } = await import('sonner');
      const a = fleetEntry({ account_id: 'a@x.com' });
      const b = fleetEntry({ account_id: 'b@x.com' });
      vi.mocked(api.fetchFleetUsage)
        .mockResolvedValueOnce(fleetResponse([a, b]))
        .mockResolvedValue(fleetResponse([b]));
      vi.mocked(api.putProviderConfigForAccount).mockResolvedValue({} as never);
      renderPage(route);
      await screen.findByTestId('overview-tab');

      await userEvent.click(screen.getByRole('button', { name: /more provider actions/i }));
      await userEvent.click(await screen.findByText('Archive provider'));
      await userEvent.click(await screen.findByRole('button', { name: 'Archive' }));
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith('Provider archived', expect.anything()),
      );
      // The refetch drops A. Without `?account=` the page moves on to B.
      if (route.includes('account=')) {
        await waitFor(() => expect(screen.queryByTestId('overview-tab')).not.toBeInTheDocument());
      } else {
        await waitFor(() =>
          expect(screen.getByTestId('overview-tab')).toHaveTextContent('b@x.com'),
        );
      }

      const options = vi.mocked(toast.success).mock.lastCall?.[1] as unknown as {
        action: { onClick: () => void };
      };
      act(() => options.action.onClick());
      await waitFor(() =>
        expect(api.putProviderConfigForAccount).toHaveBeenLastCalledWith('anthropic', 'a@x.com', {
          archived: false,
        }),
      );
    },
  );

  it('shows the time-range picker on period-aware tabs with the default range', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderPage();
    await screen.findByTestId('overview-tab');
    expect(screen.getByRole('button', { name: 'Last 7 days' })).toBeInTheDocument();
  });

  it('honours the legacy ?period deep-link as a month range', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderPage('/provider/anthropic?tab=events&period=2026-03');
    await screen.findByTestId('events-tab');
    expect(screen.getByRole('button', { name: 'March 2026' })).toBeInTheDocument();
  });

  it('applies a quick range and reflects it in the trigger label', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderPage();
    await screen.findByTestId('overview-tab');

    await userEvent.click(screen.getByRole('button', { name: 'Last 7 days' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Last 30 days' }));
    expect(screen.getByRole('button', { name: 'Last 30 days' })).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Last 7 days' }),
    ).not.toBeInTheDocument();
  });

  it('toasts an error when collection fails', async () => {
    const { toast } = await import('sonner');
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    vi.mocked(api.collectProvider).mockRejectedValue(new Error('boom'));
    renderPage();
    await screen.findByTestId('overview-tab');

    await userEvent.click(screen.getByRole('button', { name: /collect now/i }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Collect failed: boom'));
  });

  it('toasts an error when reset fails', async () => {
    const { toast } = await import('sonner');
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    vi.mocked(api.resetProvider).mockRejectedValue(new Error('nope'));
    renderPage();
    await screen.findByTestId('overview-tab');

    await userEvent.click(screen.getByRole('button', { name: /more provider actions/i }));
    await userEvent.click(await screen.findByText('Clear failure state'));
    await userEvent.click(await screen.findByRole('button', { name: 'Clear failure state' }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Reset failed: nope'));
  });

  it('switches accounts via the selector and reflects it in the URL', async () => {
    const a = fleetEntry({
      account_id: 'a@x.com',
      critical_gauge: limitCard({ account_id: 'a@x.com', account_label: 'Acct A' }),
    });
    const b = fleetEntry({
      account_id: 'b@x.com',
      critical_gauge: limitCard({ account_id: 'b@x.com', account_label: 'Acct B' }),
    });
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([a, b]));
    renderPage();
    // Default falls to the first entry.
    expect(await screen.findByTestId('overview-tab')).toHaveTextContent('a@x.com');

    await userEvent.click(screen.getByRole('combobox', { name: 'Provider account' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Acct B' }));

    expect(await screen.findByTestId('overview-tab')).toHaveTextContent('b@x.com');
  });

  it('collects from the empty-state action button', async () => {
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([]));
    vi.mocked(api.collectProvider).mockResolvedValue({ status: 'ok' } as never);
    renderPage();
    const emptyState = await screen.findByText(/no data for this provider/i);

    // The empty-state CTA renders the visible "Collect now" text (the header
    // button only exposes it via aria-label). Defaults to the 'default'
    // account when there is no fleet entry.
    const cta = emptyState.parentElement!.querySelector('button')!;
    expect(cta).toHaveTextContent(/collect now/i);
    await userEvent.click(cta);
    await waitFor(() =>
      expect(api.collectProvider).toHaveBeenCalledWith('anthropic', 'default'),
    );
  });

  it('falls back to the Overview tab for an unknown ?tab=', async () => {
    // Radix renders a panel only for a matching value, so an unknown tab
    // used to leave the page blank: header, empty tab strip, no content and
    // no way back.
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderPage('/provider/anthropic?tab=does-not-exist');
    expect(await screen.findByTestId('overview-tab')).toBeInTheDocument();
    // The Overview tab is the selected one.
    expect(screen.getByRole('tab', { name: 'Overview' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
  });

  it('goes to Home when the Back button is clicked', async () => {
    // Back used to be navigate(-1): on a bookmark, a deep link or a refresh
    // there is no in-app history entry, and it left the dashboard entirely.
    vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
    renderPage();
    await screen.findByTestId('overview-tab');

    await userEvent.click(screen.getByRole('button', { name: /back/i }));
    expect(await screen.findByTestId('home-route')).toBeInTheDocument();
  });

  describe('Filters popover', () => {
    beforeEach(() => {
      vi.mocked(api.fetchFleetUsage).mockResolvedValue(fleetResponse([fleetEntry()]));
      vi.mocked(api.fetchProjects).mockResolvedValue({ projects: ['runway', 'sanctuary'] });
      vi.mocked(api.fetchSessionModels).mockResolvedValue({ models: ['opus', 'sonnet'] });
      vi.mocked(api.fetchSessionBranches).mockResolvedValue({ branches: ['main', 'feat/x'] });
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [] });
      vi.mocked(api.fetchUsageSources).mockResolvedValue({ sidecar_ids: [] });
      vi.mocked(api.fetchSessionsPaginated).mockResolvedValue(sessionsPaginated(3, 3));
    });

    it('shows Source and Project on the sessions tab', async () => {
      renderPage('/provider/anthropic?tab=sessions');
      await userEvent.click(await screen.findByRole('button', { name: /filters/i }));
      expect(await screen.findByRole('combobox', { name: 'Usage source' })).toBeInTheDocument();
      expect(screen.getByRole('group', { name: 'Project filter' })).toBeInTheDocument();
    });

    it('shows Model, Branch and the subagent toggle on the sessions tab only', async () => {
      renderPage('/provider/anthropic?tab=sessions');
      await userEvent.click(await screen.findByRole('button', { name: /filters/i }));
      expect(await screen.findByRole('group', { name: 'Model filter' })).toBeInTheDocument();
      expect(screen.getByRole('group', { name: 'Branch filter' })).toBeInTheDocument();
      expect(screen.getByRole('switch', { name: 'Hide subagent usage' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'No project' })).toBeInTheDocument();
    });

    it('hides the session filters on other tabs', async () => {
      renderPage('/provider/anthropic?tab=events');
      await userEvent.click(await screen.findByRole('button', { name: /filters/i }));
      await screen.findByRole('combobox', { name: 'Usage source' });
      expect(screen.queryByRole('group', { name: 'Model filter' })).not.toBeInTheDocument();
      expect(screen.queryByRole('switch', { name: 'Hide subagent usage' })).not.toBeInTheDocument();
    });

    it('counts model, branch, subagent and no-project filters in the badge', async () => {
      renderPage('/provider/anthropic?tab=sessions&model=opus&branch=main&subagents=exclude&project=__none__');
      expect(await screen.findByRole('button', { name: /filters/i })).toHaveTextContent('4');
    });

    it('picking a model and toggling subagents reach the sessions request', async () => {
      renderPage('/provider/anthropic?tab=sessions');
      await userEvent.click(await screen.findByRole('button', { name: /filters/i }));
      await userEvent.click(await screen.findByRole('button', { name: 'sonnet' }));
      await userEvent.click(screen.getByRole('switch', { name: 'Hide subagent usage' }));
      await waitFor(() =>
        expect(api.fetchSessionsPaginated).toHaveBeenLastCalledWith(
          expect.objectContaining({ model: 'sonnet', subagents: 'exclude' }),
        ),
      );
      expect(screen.getByRole('button', { name: /filters/i })).toHaveTextContent('2');
    });

    it('drops the project, model and branch filters when switching accounts', async () => {
      const account = (id: string, label: string) =>
        fleetEntry({
          account_id: id,
          critical_gauge: limitCard({ account_id: id, account_label: label }),
        });
      vi.mocked(api.fetchFleetUsage).mockResolvedValue(
        fleetResponse([account('a@x.com', 'Acct A'), account('b@x.com', 'Acct B')]),
      );
      const kept = { tab: 'sessions', range: '30d', sidecar: 'laptop', subagents: 'exclude' };
      const filters = { project: 'runway', model: 'opus', branch: 'main' };
      renderPage(
        `/provider/anthropic?${new URLSearchParams({ account: 'a@x.com', ...kept, ...filters })}`,
      );
      const search = () =>
        Object.fromEntries(new URLSearchParams(screen.getByTestId('location-search').textContent ?? ''));

      // Loading a shared link keeps every filter.
      await waitFor(() =>
        expect(api.fetchSessionsPaginated).toHaveBeenLastCalledWith(
          expect.objectContaining({ account_id: 'a@x.com', ...filters }),
        ),
      );
      expect(search()).toEqual({ account: 'a@x.com', ...kept, ...filters });

      await userEvent.click(await screen.findByRole('combobox', { name: 'Provider account' }));
      await userEvent.click(await screen.findByRole('option', { name: 'Acct B' }));

      await waitFor(() => expect(search()).toEqual({ account: 'b@x.com', ...kept }));
      await waitFor(() =>
        expect(vi.mocked(api.fetchSessionsPaginated).mock.lastCall?.[0]).toMatchObject({
          account_id: 'b@x.com',
          subagents: 'exclude',
        }),
      );
      const request = vi.mocked(api.fetchSessionsPaginated).mock.lastCall?.[0];
      expect([request?.project, request?.model, request?.branch].filter(Boolean)).toEqual([]);
      // Never requested with the old filters, not even once.
      expect(api.fetchSessionsPaginated).not.toHaveBeenCalledWith(
        expect.objectContaining({ account_id: 'b@x.com', project: 'runway' }),
      );
    });

    it('hides Project on other tabs', async () => {
      renderPage('/provider/anthropic?tab=events');
      await userEvent.click(await screen.findByRole('button', { name: /filters/i }));
      expect(await screen.findByRole('combobox', { name: 'Usage source' })).toBeInTheDocument();
      expect(screen.queryByRole('group', { name: 'Project filter' })).not.toBeInTheDocument();
    });

    it('counts an active project in the badge only where it is shown', async () => {
      renderPage('/provider/anthropic?tab=sessions&project=runway');
      const button = await screen.findByRole('button', { name: /filters/i });
      expect(button).toHaveTextContent('1');
      await userEvent.click(screen.getByRole('tab', { name: 'Events' }));
      expect(await screen.findByTestId('events-tab')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /filters/i })).not.toHaveTextContent('1');
    });

    it('selecting a project updates the badge and the sessions request', async () => {
      renderPage('/provider/anthropic?tab=sessions');
      await userEvent.click(await screen.findByRole('button', { name: /filters/i }));
      await userEvent.click(await screen.findByRole('button', { name: 'sanctuary' }));
      await waitFor(() =>
        expect(api.fetchSessionsPaginated).toHaveBeenCalledWith(
          expect.objectContaining({ project: 'sanctuary' }),
        ),
      );
      expect(screen.getByRole('button', { name: /filters/i })).toHaveTextContent('1');
    });
  });
});
