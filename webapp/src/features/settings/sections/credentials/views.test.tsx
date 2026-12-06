import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import * as api from '@/api/endpoints';
import { renderWithProviders } from '@/test/utils';
import { ByMachineView } from './ByMachineView';
import { copyText } from '@/lib/clipboard';
import { ByProviderView } from './ByProviderView';
import { NeedsMappingView } from './NeedsMappingView';
import { RulesView } from './RulesView';
import { account, inventory, multiMachineInventory, source } from './testData';

vi.mock('@/api/endpoints');
vi.mock('@/lib/clipboard', () => ({ copyText: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// The unassigned-usage card and tag dialog have their own suites.
vi.mock('@/features/fleet/PendingUsageEventsCard', () => ({
  PendingUsageEventsCard: () => <div>Pending usage card</div>,
}));

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.fetchSidecars).mockResolvedValue({
    sidecars: [
      { sidecar_id: 'host-a', hostname: 'host-a', custom_name: 'Workstation' },
    ] as never,
  });
  vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [] });
});

describe('ByProviderView', () => {
  it('lists the same credential once per machine under one account', () => {
    // The original token-health bug: four machines, one visible row.
    renderWithProviders(<ByProviderView providers={multiMachineInventory().providers} />);

    expect(screen.getByRole('heading', { name: 'Gemini' })).toBeInTheDocument();
    expect(screen.getByText('Work')).toBeInTheDocument();
    expect(screen.getByText('3 credentials')).toBeInTheDocument();
    const list = screen.getByRole('list', { name: /Work credentials/i });
    // The unreported one is folded away until asked for.
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
    expect(within(list).getByText(/DEV-01/)).toBeInTheDocument();
    expect(within(list).getByText(/MacBook/)).toBeInTheDocument();
    expect(within(list).queryByText(/mgmt/)).not.toBeInTheDocument();
  });

  it('folds inactive credentials behind a toggle and shows them on request', async () => {
    renderWithProviders(<ByProviderView providers={multiMachineInventory().providers} />);
    await userEvent.click(screen.getByRole('button', { name: 'Show 1 inactive credential' }));

    const list = screen.getByRole('list', { name: /Work credentials/i });
    expect(within(list).getAllByRole('listitem')).toHaveLength(3);
    expect(within(list).getByText(/mgmt/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Hide inactive credentials' }));
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
  });

  it('shows every credential when none of them is healthy', () => {
    const dead = [
      source({ source_id: 'a', status: 'expired', machine_name: 'one' }),
      source({ source_id: 'b', status: 'invalid', machine_name: 'two' }),
    ];
    renderWithProviders(
      <ByProviderView
        providers={[{ provider_id: 'gemini', name: 'Gemini', accounts: [account(dead)] }]}
      />,
    );
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: /inactive/ })).not.toBeInTheDocument();
  });

  it('says where the account data comes from', () => {
    renderWithProviders(<ByProviderView providers={multiMachineInventory().providers} />);
    expect(
      screen.getByText(/Data from oauth_creds\.json on DEV-01 · collected just now/),
    ).toBeInTheDocument();
  });

  it('says so when no collection has succeeded yet', () => {
    renderWithProviders(
      <ByProviderView
        providers={[{ provider_id: 'gemini', name: 'Gemini', accounts: [account([source()])] }]}
      />,
    );
    expect(screen.getByText('No successful collection recorded yet')).toBeInTheDocument();
  });

  it('marks a retired account as archived', () => {
    // A credential parked on a retired account is visible here, but the
    // account row must say the account is retired — otherwise a parked
    // credential reads like an active one.
    renderWithProviders(
      <ByProviderView
        providers={[
          {
            provider_id: 'gemini',
            name: 'Gemini',
            accounts: [account([source()], { archived: true })],
          },
        ]}
      />,
    );
    expect(screen.getByText('archived')).toBeInTheDocument();
  });

  it('does not mark a live account as archived', () => {
    renderWithProviders(
      <ByProviderView
        providers={[{ provider_id: 'gemini', name: 'Gemini', accounts: [account([source()])] }]}
      />,
    );
    expect(screen.queryByText('archived')).not.toBeInTheDocument();
  });

  it('names an unidentified account instead of showing a placeholder id', () => {
    renderWithProviders(
      <ByProviderView
        providers={[
          {
            provider_id: 'gemini',
            name: 'Gemini',
            accounts: [
              account([source({ account_id: 'default', identity_pending: true, mapping: 'pending' })], {
                account_id: 'default',
                identity_pending: true,
                status: 'unknown',
              }),
            ],
          },
        ]}
      />,
    );
    expect(screen.getByText('Needs an account', { selector: 'p' })).toBeInTheDocument();
  });
});

describe('account actions', () => {
  const stale = (id: string, o = {}) =>
    source({ source_id: id, status: 'expired', machine_stale: true, machine_name: id, ...o });
  const render = (sources = [source({ is_active: true }), stale('gone-1'), stale('gone-2')]) =>
    renderWithProviders(
      <ByProviderView
        providers={[{ provider_id: 'gemini', name: 'Gemini', accounts: [account(sources)] }]}
      />,
    );

  it('removes the stale credentials of an account in one confirmed call', async () => {
    vi.mocked(api.removeCredentialSources).mockResolvedValue({
      removed: ['gone-1', 'gone-2'],
      skipped: [],
    });
    render();

    await userEvent.click(screen.getByRole('button', { name: /Remove 2 stale/ }));
    const dialog = await screen.findByRole('dialog');
    expect(api.removeCredentialSources).not.toHaveBeenCalled();
    expect(within(dialog).getByText(/come back if the machine reports them again/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));

    await waitFor(() =>
      expect(api.removeCredentialSources).toHaveBeenCalledWith('gemini', 'alice@example.com', [
        'gone-1',
        'gone-2',
      ]),
    );
    expect(toast.success).toHaveBeenCalledWith('Removed 2 credentials');
  });

  it('only offers bulk removal for credentials that will stay gone', () => {
    // An expired credential on a machine that is still reporting would simply reappear.
    render([source({ is_active: true }), source({ source_id: 'x', status: 'expired' })]);
    expect(screen.queryByRole('button', { name: /stale/ })).not.toBeInTheDocument();
  });

  it('does not offer bulk removal in the By machine view (the endpoint is per account)', () => {
    const inv = inventory({
      providers: [
        {
          provider_id: 'gemini',
          name: 'Gemini',
          accounts: [account([source({ is_active: true }), stale('gone-1')])],
        },
      ],
      machines: [
        { machine_id: 'host-a', name: 'Workstation', last_seen: null, credential_count: 2, unmapped_count: 0 },
      ],
    });
    renderWithProviders(<ByMachineView inventory={inv} />);
    expect(screen.queryByRole('button', { name: /stale/ })).not.toBeInTheDocument();
  });

  it('re-tests an account live and shows each credential\'s result', async () => {
    vi.mocked(api.probeCredentialSources).mockResolvedValue({
      provider_id: 'gemini',
      account_id: 'alice@example.com',
      probed_at: new Date().toISOString(),
      sources: [{ source_id: 'sidecar:a', outcome: 'healthy', probed: true, cards: 3, duration_ms: 420 }],
    });
    render([source({ is_active: true })]);

    await userEvent.click(screen.getByRole('button', { name: /^Re-test/ }));

    expect(api.probeCredentialSources).toHaveBeenCalledWith('gemini', 'alice@example.com');
    expect(await screen.findByText('Working')).toBeInTheDocument();
    expect(screen.getByText('420 ms')).toBeInTheDocument();
  });

  it('explains a rate-limited re-test', async () => {
    vi.mocked(api.probeCredentialSources).mockRejectedValue(new Error('429 Too Many Requests'));
    render([source()]);
    await userEvent.click(screen.getByRole('button', { name: /^Re-test/ }));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Re-test is rate-limited; try again in a minute'),
    );
  });

  it('copies diagnostics, and shows the text when the clipboard is unavailable', async () => {
    vi.mocked(copyText).mockResolvedValueOnce(true);
    render([source({ is_active: true })]);
    await userEvent.click(screen.getByRole('button', { name: /Copy diagnostics/ }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Diagnostics copied'));
    expect(vi.mocked(copyText).mock.calls[0][0]).toContain('Runway credentials — Gemini');

    vi.mocked(copyText).mockResolvedValueOnce(false);
    await userEvent.click(screen.getByRole('button', { name: /Copy diagnostics/ }));
    const area = await screen.findByRole('textbox', { name: 'Diagnostics' });
    expect((area as HTMLTextAreaElement).value).toContain('Credentials (1):');
  });
});

describe('ByMachineView', () => {
  it('groups credentials under the machine that reported them', () => {
    renderWithProviders(<ByMachineView inventory={multiMachineInventory()} />);

    expect(screen.getByRole('heading', { name: 'DEV-01' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'MacBook' })).toBeInTheDocument();
    const list = screen.getByRole('list', { name: 'DEV-01 credentials' });
    expect(within(list).getByText(/Gemini · Work/)).toBeInTheDocument();
  });

  it('links a machine with unmapped credentials to the Needs mapping view', () => {
    renderWithProviders(<ByMachineView inventory={multiMachineInventory()} />);
    const link = screen.getByRole('link', { name: /MacBook: 2 need mapping/i });
    expect(link).toHaveAttribute('href', '/?view=mapping');
  });

  it('says so when a machine reports nothing', () => {
    renderWithProviders(
      <ByMachineView
        inventory={inventory({
          machines: [
            { machine_id: 'idle', name: 'Idle box', last_seen: null, credential_count: 0, unmapped_count: 0 },
          ],
        })}
      />,
    );
    expect(screen.getByText('This machine reports no credentials.')).toBeInTheDocument();
  });

  it('labels credentials whose account is still unknown', () => {
    const pending = account(
      [source({ account_id: 'default', identity_pending: true, mapping: 'pending' })],
      { account_id: 'default', identity_pending: true },
    );
    renderWithProviders(
      <ByMachineView
        inventory={inventory({
          providers: [{ provider_id: 'gemini', name: 'Gemini', accounts: [pending] }],
          machines: [
            { machine_id: 'host-a', name: 'Workstation', last_seen: null, credential_count: 1, unmapped_count: 0 },
          ],
        })}
      />,
    );
    expect(screen.getByText(/Gemini · needs an account/)).toBeInTheDocument();
  });
});

describe('NeedsMappingView', () => {
  const entry = {
    sidecar_id: 'host-a',
    provider_id: 'chatgpt',
    credential_origin: 'path:/home/u/.codex/auth.json',
    first_seen: new Date().toISOString(),
    claimed_account_id: 'alice@example.com',
  };

  it('celebrates an empty queue', async () => {
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({ items: [], counts_by_sidecar: {} });
    renderWithProviders(<NeedsMappingView pendingUsageEvents={0} />);
    expect(await screen.findByText('Every credential has an account')).toBeInTheDocument();
    expect(screen.queryByText('Pending usage card')).not.toBeInTheDocument();
  });

  it('lists credentials with the machine name and any claimed identity', async () => {
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [entry],
      counts_by_sidecar: { 'host-a': 1 },
    });
    renderWithProviders(<NeedsMappingView pendingUsageEvents={0} />);

    const list = await screen.findByRole('list', { name: 'Credentials without an account' });
    expect(within(list).getByText('path:/home/u/.codex/auth.json')).toBeInTheDocument();
    expect(await within(list).findByText(/on Workstation/)).toBeInTheDocument();
    expect(within(list).getByText(/claims alice@example.com/)).toBeInTheDocument();
    // One credential: no bulk action.
    expect(screen.queryByRole('button', { name: /assign all/i })).not.toBeInTheDocument();
  });

  it('offers to assign all when several are waiting, and shows unassigned usage', async () => {
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [entry, { ...entry, credential_origin: 'env:CHATGPT_TOKEN' }],
      counts_by_sidecar: { 'host-a': 2 },
    });
    renderWithProviders(<NeedsMappingView pendingUsageEvents={4} />);

    expect(await screen.findByRole('button', { name: 'Assign all (2)' })).toBeInTheDocument();
    expect(screen.getByText('Pending usage card')).toBeInTheDocument();
  });

  it('opens the resolver for the chosen credential', async () => {
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [entry],
      counts_by_sidecar: { 'host-a': 1 },
    });
    renderWithProviders(<NeedsMappingView pendingUsageEvents={0} />);

    await userEvent.click(await screen.findByRole('button', { name: 'Assign account' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/chatgpt · path:\/home\/u\/\.codex\/auth\.json/)).toBeInTheDocument();
  });
});

describe('NeedsMappingView deep link', () => {
  const entry = {
    sidecar_id: 'host-a',
    provider_id: 'deepseek',
    credential_origin: 'env:DEEPSEEK_API_KEY',
    first_seen: new Date().toISOString(),
    claimed_account_id: null,
  };
  const other = { ...entry, provider_id: 'chatgpt', credential_origin: 'env:CHATGPT_TOKEN' };

  it('opens the dialog for the origin named in the link, and only that one', async () => {
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [other, entry],
      counts_by_sidecar: { 'host-a': 2 },
    });
    renderWithProviders(<NeedsMappingView pendingUsageEvents={0} />, {
      route:
        '/settings/credentials?view=mapping&sidecar=host-a&provider=deepseek&origin=env%3ADEEPSEEK_API_KEY',
    });

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/deepseek · env:DEEPSEEK_API_KEY/)).toBeInTheDocument();
    expect(within(dialog).queryByText(/chatgpt/)).not.toBeInTheDocument();
  });

  it('consumes the deep link so closing the dialog stays closed', async () => {
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [entry],
      counts_by_sidecar: { 'host-a': 1 },
    });
    const { client } = renderWithProviders(<NeedsMappingView pendingUsageEvents={0} />, {
      route:
        '/settings/credentials?view=mapping&sidecar=host-a&provider=deepseek&origin=env%3ADEEPSEEK_API_KEY',
    });

    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await client.invalidateQueries({ queryKey: ['fleet', 'untagged_credentials', 'all'] });
    await waitFor(() => expect(screen.queryByRole('dialog')?.getAttribute('data-state')).not.toBe('open'));
  });

  it('matches a fingerprinted origin by the link\'s plain one', async () => {
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [{ ...entry, credential_origin: 'env:DEEPSEEK_API_KEY#86e40eb64385' }],
      counts_by_sidecar: { 'host-a': 1 },
    });
    renderWithProviders(<NeedsMappingView pendingUsageEvents={0} />, {
      route:
        '/settings/credentials?view=mapping&sidecar=host-a&provider=deepseek&origin=env%3ADEEPSEEK_API_KEY',
    });
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });

  it('stays closed when the origin is no longer waiting', async () => {
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [other],
      counts_by_sidecar: { 'host-a': 1 },
    });
    renderWithProviders(<NeedsMappingView pendingUsageEvents={0} />, {
      route:
        '/settings/credentials?view=mapping&sidecar=host-a&provider=deepseek&origin=env%3ADEEPSEEK_API_KEY',
    });

    expect(await screen.findByText('env:CHATGPT_TOKEN')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('RulesView', () => {
  const rule = {
    provider_id: 'anthropic',
    credential_origin: 'provider:anthropic',
    account_id: 'team@example.com',
    sidecar_id: 'host-a',
    set_by: 'operator',
    set_at: null,
  };

  it('shows each rule with the machine it applies to', async () => {
    vi.mocked(api.fetchCredentialTags).mockResolvedValue({
      items: [rule, { ...rule, credential_origin: 'env:X', sidecar_id: null }],
    });
    renderWithProviders(<RulesView />);

    expect(await screen.findByText('on Workstation')).toBeInTheDocument();
    expect(screen.getByText('on all machines')).toBeInTheDocument();
  });

  it('marks a rule no machine matches any more, with when it last matched', async () => {
    vi.mocked(api.fetchCredentialTags).mockResolvedValue({
      items: [
        { ...rule, credential_origin: 'path:/home/u/gone.json', stale: true, last_matched_at: null },
        {
          ...rule,
          credential_origin: 'path:/home/u/old.json',
          stale: true,
          last_matched_at: '2026-09-01T10:00:00Z',
        },
        { ...rule, credential_origin: 'path:/home/u/live.json', stale: false },
      ],
    });
    renderWithProviders(<RulesView />);

    expect(await screen.findByText(/No credential has matched this rule/)).toBeInTheDocument();
    expect(screen.getByText(/No credential seen since/)).toBeInTheDocument();
    // Only the two stale rules are marked, and the marker points at the fix.
    expect(screen.getAllByText(/Data Health can remove it/)).toHaveLength(2);
  });

  const codex = {
    ...rule,
    provider_id: 'chatgpt',
    credential_origin: 'path:/home/u/.codex/auth.json#fp',
    account_id: 'alice@example.com',
    origin_label: 'auth.json',
    origin_app: 'Codex CLI',
    origin_path: '~/.codex/auth.json',
  };

  it('labels a rule by the app that owns the file and the provider by name', async () => {
    vi.mocked(api.fetchCredentialTags).mockResolvedValue({ items: [codex] });
    renderWithProviders(<RulesView providerNames={{ chatgpt: 'ChatGPT Codex' }} />);

    expect(await screen.findByText('Codex CLI · auth.json')).toHaveAttribute(
      'title',
      '~/.codex/auth.json',
    );
    expect(screen.getByRole('heading', { name: /ChatGPT Codex/ })).toBeInTheDocument();
  });

  it('names a cookie rule as a browser cookie, and says which browser holds it', async () => {
    vi.mocked(api.fetchCredentialTags).mockResolvedValue({
      items: [
        {
          ...rule,
          credential_origin: 'cookie:opencode/Chrome/Profile 1/Cookies',
          origin_label: 'Browser cookie',
          origin_app: 'Browser',
          origin_detail: 'Chrome · Profile 1',
        },
      ],
    });
    renderWithProviders(<RulesView />);

    // The origin string alone reads like a path; the rule says what it is.
    expect(await screen.findByText('Browser cookie (Chrome · Profile 1)')).toBeInTheDocument();
  });

  it('does not repeat an app the label already names', async () => {
    vi.mocked(api.fetchCredentialTags).mockResolvedValue({
      items: [
        {
          ...rule,
          credential_origin: 'keychain:Claude Desktop/oauth/slot',
          origin_label: 'Claude Desktop OAuth',
          origin_app: 'Claude Desktop',
        },
      ],
    });
    renderWithProviders(<RulesView />);

    expect(await screen.findByText('Claude Desktop OAuth')).toBeInTheDocument();
    expect(screen.queryByText('Claude Desktop · Claude Desktop OAuth')).not.toBeInTheDocument();
  });

  it('groups by machine and filters by scope and search', async () => {
    vi.mocked(api.fetchCredentialTags).mockResolvedValue({
      items: [codex, { ...rule, sidecar_id: null }],
    });
    renderWithProviders(<RulesView providerNames={{ chatgpt: 'ChatGPT Codex' }} />);
    await screen.findByText('Codex CLI · auth.json');

    await userEvent.click(screen.getByRole('button', { name: 'Machine' }));
    expect(screen.getByRole('heading', { name: /Workstation/ })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /All machines/ })).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'All machines' }));
    expect(screen.queryByText('Codex CLI · auth.json')).not.toBeInTheDocument();
    expect(screen.getByText(/team@example.com/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'All' }));
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search rules' }), 'codex');
    expect(screen.getByText('Codex CLI · auth.json')).toBeInTheDocument();
    expect(screen.queryByText(/team@example.com/)).not.toBeInTheDocument();

    await userEvent.type(screen.getByRole('searchbox', { name: 'Search rules' }), 'zzz');
    expect(screen.getByText(/No rules match these filters \(2 total\)/)).toBeInTheDocument();
  });

  it('explains an empty rule list', async () => {
    vi.mocked(api.fetchCredentialTags).mockResolvedValue({ items: [] });
    renderWithProviders(<RulesView />);
    expect(await screen.findByText('No assignment rules')).toBeInTheDocument();
  });

  it('shows a load failure instead of silently vanishing', async () => {
    vi.mocked(api.fetchCredentialTags).mockRejectedValue(new Error('backend down'));
    renderWithProviders(<RulesView />);
    expect(await screen.findByText(/Couldn't load rules: backend down/)).toBeInTheDocument();
  });

  it('confirms before removing a rule', async () => {
    vi.mocked(api.fetchCredentialTags).mockResolvedValue({ items: [rule] });
    vi.mocked(api.deleteCredentialTag).mockResolvedValue({ ok: true } as never);
    renderWithProviders(<RulesView />);

    await userEvent.click(await screen.findByRole('button', { name: /remove rule/i }));
    const dialog = await screen.findByRole('dialog');
    expect(api.deleteCredentialTag).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole('button', { name: /^remove$/i }));

    await waitFor(() => expect(api.deleteCredentialTag).toHaveBeenCalledWith(rule));
    expect(toast.success).toHaveBeenCalledWith('Rule removed');
  });

  it('reports a failed removal', async () => {
    vi.mocked(api.fetchCredentialTags).mockResolvedValue({ items: [rule] });
    vi.mocked(api.deleteCredentialTag).mockRejectedValue(new Error('denied'));
    renderWithProviders(<RulesView />);

    await userEvent.click(await screen.findByRole('button', { name: /remove rule/i }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /^remove$/i }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('denied'));
  });
});

it('shows directory diagnostics for a machine with no credentials', async () => {
  renderWithProviders(<ByMachineView inventory={inventory({ machines: [{ machine_id: 'empty', name: 'Empty machine', credential_count: 0, unmapped_count: 0, login_dirs_report: { applied: { claude_config_dirs: [], codex_home: [] }, searched: { anthropic: ['/home/missing'], chatgpt: ['/home/codex'] } } }] })} />);
  expect(screen.getByText('This machine reports no credentials.')).toBeVisible();
  await userEvent.click(screen.getByText('Login directories searched'));
  expect(screen.getByText('/home/missing')).toBeVisible();
  expect(screen.getByRole('link', { name: 'Configure login directories' })).toHaveAttribute('href', '/fleet?settings=empty');
});
