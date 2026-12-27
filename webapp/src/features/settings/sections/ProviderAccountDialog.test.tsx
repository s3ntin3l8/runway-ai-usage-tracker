// Tests for the per-account edit dialog introduced in #286. The dialog opens
// from `ProviderDetailDialog`'s "Edit" ⋮ menu item and lets the user update
// the account_label / poll interval / per-strategy enable toggles / credentials
// absent. Clear-button tests for the credential inputs (#287) live in
// `ProviderAccountDialog.test.tsx` on the wizard branch.

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createElement } from 'react';
import { toast } from 'sonner';
import * as api from '@/api/endpoints';
import type { ProviderConfig } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { ProviderAccountDialog } from './ProviderAccountDialog';

const dndContexts = vi.hoisted(() => [] as Array<Record<string, (...args: any[]) => void>>);
vi.mock('@dnd-kit/core', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@dnd-kit/core')>();
  return {
    ...actual,
    DndContext: ({ children, ...props }: any) => {
      dndContexts.push(props);
      return createElement(actual.DndContext, props, children);
    },
  };
});

vi.mock('@/api/endpoints');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

const anthropic: ProviderConfig = {
  provider_id: 'anthropic',
  name: 'Anthropic',
  enabled: true,
  api_key_set: true,
  session_cookie_set: false,
  account_label: 'Alice',
  effective_poll_interval: 60,
  supports_api_key: true,
  supports_session_cookie: false,
  api_key_label: 'API key', // pragma: allowlist secret
  collection_strategies: [{ id: 'api', enabled: true }, { id: 'web', enabled: false }],
  supported_strategies: [{ id: 'api', enabled: true }, { id: 'web', enabled: true }],
  accounts: [
    {
      account_id: 'alice@example.com',
      account_label: 'Alice',
      enabled: true,
      api_key_set: true,
      session_cookie_set: false,
      poll_interval_seconds: 60,
      collection_strategies: null,
      is_orphaned: false,
    },
  ],
  account_count: 1,
};

function renderDialog() {
  return renderWithProviders(
    <ProviderAccountDialog
      provider={anthropic}
      accountId="alice@example.com"
      onClose={() => {}}
    />,
  );
}

describe('ProviderAccountDialog — form fields and save (#286)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('loads and saves the OpenCode workspace ID', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    const opencode: ProviderConfig = {
      ...anthropic,
      provider_id: 'opencode',
      name: 'OpenCode',
      accounts: [
        {
          ...anthropic.accounts[0],
          opencode_workspace_id: 'workspace-old',
        },
      ],
    };
    renderWithProviders(
      <ProviderAccountDialog provider={opencode} accountId="alice@example.com" onClose={() => {}} />,
    );
    const dialog = await screen.findByRole('dialog');
    const workspaceInput = within(dialog).getByLabelText(/OpenCode workspace ID/i);
    expect(workspaceInput).toHaveValue('workspace-old');
    await userEvent.clear(workspaceInput);
    await userEvent.type(workspaceInput, 'workspace-new');
    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith(
        'opencode',
        'alice@example.com',
        expect.objectContaining({ opencode_workspace_id: 'workspace-new' }),
      ),
    );
  });

  it('lists credential sources and saves their enabled preferences', async () => {
    vi.mocked(api.patchCredentialSources).mockResolvedValue({ status: 'saved' });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'saved' });
    const provider: ProviderConfig = {
      ...anthropic,
      accounts: [
        {
          ...anthropic.accounts[0],
          credential_sources: [
            {
              source_id: 'sidecar:browser',
              source_type: 'sidecar',
              source_label: 'Browser cookie',
              sidecar_id: 'laptop',
              enabled: true,
              priority: 0,
              last_seen: null,
              health: 'healthy',
              available: true,
            },
            {
              source_id: 'sidecar:cli',
              source_type: 'sidecar',
              source_label: 'CLI credentials',
              sidecar_id: 'laptop',
              enabled: true,
              priority: 2,
              last_seen: null,
              health: 'unavailable',
              available: false,
            },
            {
              source_id: 'sidecar:partial',
              source_type: 'sidecar',
              source_label: 'Partially successful collector',
              sidecar_id: 'server',
              enabled: true,
              priority: 1,
              last_seen: null,
              health: 'degraded',
              available: true,
            },
            {
              source_id: 'config:anthropic:alice@example.com',
              source_type: 'config',
              source_label: 'Manual configuration',
              sidecar_id: null,
              enabled: true,
              priority: 3,
              last_seen: null,
              health: 'unavailable',
              available: false,
            },
            {
              source_id: 'sidecar:fresh',
              source_type: 'sidecar',
              source_label: 'fresh.json',
              sidecar_id: null,
              enabled: true,
              priority: 4,
              last_seen: null,
              health: 'untried',
              available: true,
            },
          ],
        },
      ],
    };
    renderWithProviders(
      <ProviderAccountDialog provider={provider} accountId="alice@example.com" onClose={() => {}} />,
    );

    expect(screen.getByText('Browser cookie')).toBeInTheDocument();
    expect(screen.getByText('Available')).toBeInTheDocument();
    expect(screen.getByText('Not yet tried')).toBeInTheDocument();
    expect(screen.getByText('Quota collected; some requests were rejected')).toBeInTheDocument();
    expect(screen.getByText('Sidecar unavailable or credential expired')).toBeInTheDocument();
    expect(screen.getByText('Manual configuration is not currently available')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('switch', { name: 'Enable Browser cookie' }));
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    await waitFor(() => expect(api.patchCredentialSources).toHaveBeenCalledWith(
      'anthropic',
      'alice@example.com',
      [
        { source_id: 'sidecar:browser', enabled: false, priority: 0 },
        { source_id: 'sidecar:partial', enabled: true, priority: 1 },
        { source_id: 'sidecar:cli', enabled: true, priority: 2 },
        { source_id: 'config:anthropic:alice@example.com', enabled: true, priority: 3 },
        { source_id: 'sidecar:fresh', enabled: true, priority: 4 },
      ],
      false,
    ));
  });

  it('does not rewrite the source order when only an unrelated field changes', async () => {
    // That PATCH is audited and can fan out to every machine; saving a label must not
    // trigger it.
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'saved' });
    const provider: ProviderConfig = {
      ...anthropic,
      accounts: [
        {
          ...anthropic.accounts[0],
          credential_sources: [
            {
              source_id: 'sidecar:cli',
              source_type: 'sidecar',
              source_label: 'CLI credentials',
              sidecar_id: 'laptop',
              enabled: true,
              priority: 0,
              last_seen: null,
              health: 'healthy',
              available: true,
            },
          ],
        },
      ],
    };
    renderWithProviders(
      <ProviderAccountDialog provider={provider} accountId="alice@example.com" onClose={() => {}} />,
    );

    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    await waitFor(() => expect(api.putProviderConfig).toHaveBeenCalled());
    expect(api.patchCredentialSources).not.toHaveBeenCalled();
  });

  it('shows the machine name instead of the raw sidecar id, and links to all credentials', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [{ sidecar_id: 'laptop', hostname: 'laptop', custom_name: 'My Laptop' }] as never,
    });
    const provider: ProviderConfig = {
      ...anthropic,
      accounts: [
        {
          ...anthropic.accounts[0],
          credential_sources: [
            {
              source_id: 'sidecar:cli',
              source_type: 'sidecar',
              source_label: 'CLI credentials',
              sidecar_id: 'laptop',
              enabled: true,
              priority: 0,
              last_seen: null,
              health: 'healthy',
              available: true,
            },
          ],
        },
      ],
    };
    renderWithProviders(
      <ProviderAccountDialog provider={provider} accountId="alice@example.com" onClose={() => {}} />,
    );

    expect(await screen.findByText(/· My Laptop/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /see every credential/i })).toHaveAttribute(
      'href',
      '/settings/credentials',
    );
  });

  it('reorders sources through the accessible drag handlers', async () => {
    vi.mocked(api.patchCredentialSources).mockResolvedValue({ status: 'saved' });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'saved' });
    dndContexts.length = 0;
    const provider: ProviderConfig = {
      ...anthropic,
      collection_strategies: [],
      supported_strategies: [],
      accounts: [
        {
          ...anthropic.accounts[0],
          collection_strategies: [],
          credential_sources: [
            {
              source_id: 'sidecar:browser',
              source_type: 'sidecar',
              source_label: 'Browser cookie',
              sidecar_id: 'laptop',
              enabled: true,
              priority: 0,
              health: 'healthy',
              available: true,
            },
            {
              source_id: 'sidecar:cli',
              source_type: 'sidecar',
              source_label: 'CLI credentials',
              sidecar_id: 'laptop',
              enabled: true,
              priority: 1,
              health: 'healthy',
              available: true,
            },
          ],
        },
      ],
    };
    renderWithProviders(
      <ProviderAccountDialog provider={provider} accountId="alice@example.com" onClose={() => {}} />,
    );

    await userEvent.click(screen.getByRole('checkbox', { name: /Apply matching credential origins/ }));
    const handlers = dndContexts.at(-1)!;
    handlers.onDragStart?.({});
    handlers.onDragCancel?.({});
    handlers.onDragEnd?.({
      active: { id: 'sidecar:cli' },
      over: { id: 'sidecar:browser' },
    });
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    await waitFor(() => expect(api.patchCredentialSources).toHaveBeenCalledWith(
      'anthropic',
      'alice@example.com',
      [
        { source_id: 'sidecar:cli', enabled: true, priority: 0 },
        { source_id: 'sidecar:browser', enabled: true, priority: 1 },
      ],
      true,
    ));
  });

  it('pre-fills the form fields from the existing account', async () => {
    renderDialog();
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByLabelText(/Account label/i)).toHaveValue('Alice');
    expect(within(dialog).getByLabelText(/Poll interval/i)).toHaveValue(60);
    // api_key is intentionally empty (don't pre-fill secrets).
    expect(within(dialog).getByLabelText(/API key/i)).toHaveValue('');
  });

  it.each([
    ['a stored interval is emptied', 60, 0],
    ['an empty field is left untouched', null, null],
  ])('sends the right poll interval when %s', async (_name, stored, sent) => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    const provider: ProviderConfig = {
      ...anthropic,
      accounts: [{ ...anthropic.accounts[0], poll_interval_seconds: stored }],
    };
    renderWithProviders(
      <ProviderAccountDialog provider={provider} accountId="alice@example.com" onClose={() => {}} />,
    );
    const dialog = await screen.findByRole('dialog');
    if (stored != null) await userEvent.clear(within(dialog).getByLabelText(/Poll interval/i));
    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith(
        'anthropic',
        'alice@example.com',
        expect.objectContaining({ poll_interval_seconds: sent }),
      ),
    );
  });

  it('renders the strategy toggles in their enabled/disabled state', async () => {
    renderDialog();
    const dialog = await screen.findByRole('dialog');
    // No strategies on the account → falls back to supported_strategies.
    const apiStrategy = within(dialog).getByRole('switch', { name: /^api$/i });
    const webStrategy = within(dialog).getByRole('switch', { name: /^web$/i });
    expect(apiStrategy).toBeChecked();
    expect(webStrategy).toBeChecked();
  });

  it('toggles a strategy off before saving', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderDialog();
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('switch', { name: /^web$/i }));
    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith(
        'anthropic',
        'alice@example.com',
        expect.objectContaining({
          collection_strategies: [
            { id: 'api', enabled: true },
            { id: 'web', enabled: false },
          ],
        }),
      ),
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/Anthropic · Alice/),
      ),
    );
  });

  it('sends the typed api_key when the user enters one', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderDialog();
    const dialog = await screen.findByRole('dialog');
    await userEvent.clear(within(dialog).getByLabelText(/Account label/i));
    await userEvent.type(within(dialog).getByLabelText(/Account label/i), 'Renamed');
    await userEvent.type(within(dialog).getByLabelText(/API key/i), 'sk-rotated'); // pragma: allowlist secret
    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith(
        'anthropic',
        'alice@example.com',
        expect.objectContaining({
          account_label: 'Renamed',
          api_key: 'sk-rotated', // pragma: allowlist secret
          enabled: true,
        }),
      ),
    );
  });

  it('omits untouched credentials from the save body', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderDialog();
    const dialog = await screen.findByRole('dialog');
    await userEvent.clear(within(dialog).getByLabelText(/Account label/i));
    await userEvent.type(within(dialog).getByLabelText(/Account label/i), 'Work');
    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    const body = vi.mocked(api.putProviderConfig).mock.calls[0]?.[2] ?? {};
    expect(body).not.toHaveProperty('api_key');
    expect(body).not.toHaveProperty('session_cookie');
  });

  it('surfaces a save error via toast.error', async () => {
    vi.mocked(api.putProviderConfig).mockRejectedValue(new Error('save failed'));

    renderDialog();
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('save failed'));
  });

  it('renders the Account-not-found empty state when accountId is missing', async () => {
    renderWithProviders(
      <ProviderAccountDialog
        provider={anthropic}
        accountId="ghost@example.com"
        onClose={() => {}}
      />,
    );
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/account not found/i)).toBeInTheDocument();
  });
});

describe('ProviderAccountDialog — Clear buttons (#287 / #273)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('clears the stored api_key when the Clear button is clicked (#273)', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });

    renderDialog();
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('button', { name: /^clear$/i })).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('button', { name: /^clear$/i }));
    // After Clear: the Clear button hides itself, the input flips into the
    // "Will be cleared on save" placeholder, and the value is empty +
    // disabled (preventing accidental type-over that would race the flag).
    expect(within(dialog).queryByRole('button', { name: /^clear$/i })).not.toBeInTheDocument();
    expect(within(dialog).getByLabelText(/API key/i)).toHaveValue('');
    expect(within(dialog).getByLabelText(/API key/i)).toBeDisabled();
    expect(
      within(dialog).getByPlaceholderText(/will be cleared on save/i),
    ).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    expect(api.putProviderConfig).toHaveBeenCalledWith(
      'anthropic',
      'alice@example.com',
      expect.objectContaining({ clear_api_key: true }),
    );
    // api_key must NOT be sent alongside clear_api_key — the flag wins.
    const callBody = vi.mocked(api.putProviderConfig).mock.calls[0][2];
    expect(callBody).not.toHaveProperty('api_key');
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/Anthropic/),
      ),
    );
  });

  it('does not show the Clear button when no api_key is set (new accounts)', async () => {
    const fresh: ProviderConfig = {
      ...anthropic,
      accounts: [
        {
          ...anthropic.accounts[0],
          api_key_set: false,
          session_cookie_set: false,
        },
      ],
    };

    renderWithProviders(
      <ProviderAccountDialog provider={fresh} accountId="alice@example.com" onClose={() => {}} />,
    );
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByRole('button', { name: /^clear$/i })).not.toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Save body shape (#287)
  // ---------------------------------------------------------------------------

  it('saves without credentials when neither input is typed — body has no api_key / session_cookie / clear_*', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });

    renderDialog();
    const dialog = await screen.findByRole('dialog');
    // Edit the label so the body has at least one field to assert against.
    await userEvent.clear(within(dialog).getByLabelText(/Account label/i));
    await userEvent.type(within(dialog).getByLabelText(/Account label/i), 'Renamed');

    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    const body = vi.mocked(api.putProviderConfig).mock.calls[0]?.[2] ?? {};
    expect(body).not.toHaveProperty('api_key');
    expect(body).not.toHaveProperty('session_cookie');
    expect(body).not.toHaveProperty('clear_api_key');
    expect(body).not.toHaveProperty('clear_session_cookie');
    expect(body).toMatchObject({ account_label: 'Renamed', enabled: true });
  });

  it('sends the typed api_key and omits clear_api_key when the user types a new credential', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });

    renderDialog();
    const dialog = await screen.findByRole('dialog');
    await userEvent.type(within(dialog).getByLabelText(/API key/i), 'sk-rotated'); // pragma: allowlist secret

    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    expect(api.putProviderConfig).toHaveBeenCalledWith(
      'anthropic',
      'alice@example.com',
      expect.objectContaining({ api_key: 'sk-rotated' }), // pragma: allowlist secret
    );
    const body = vi.mocked(api.putProviderConfig).mock.calls[0]?.[2] ?? {};
    expect(body).not.toHaveProperty('clear_api_key');
  });

  // ---------------------------------------------------------------------------
  // session_cookie Clear button (#287)
  // ---------------------------------------------------------------------------

  it('shows the Clear button next to session_cookie when session_cookie_set=true', async () => {
    const withCookie: ProviderConfig = {
      ...anthropic,
      supports_session_cookie: true,
      accounts: [
        {
          ...anthropic.accounts[0],
          api_key_set: false,
          session_cookie_set: true,
        },
      ],
    };
    renderWithProviders(
      <ProviderAccountDialog
        provider={withCookie}
        accountId="alice@example.com"
        onClose={() => {}}
      />,
    );
    const dialog = await screen.findByRole('dialog');
    // Two Clear buttons in the DOM (api_key hidden because api_key_set=false,
    // session_cookie visible). Match exactly the cookie one by its context.
    expect(within(dialog).getAllByRole('button', { name: /^clear$/i })).toHaveLength(1);
  });

  // ---------------------------------------------------------------------------
  // Defensive branch — account not found (#287 follow-up)
  // ---------------------------------------------------------------------------

  it('renders an "Account not found" empty-state when accountId is not in provider.accounts', async () => {
    renderWithProviders(
      <ProviderAccountDialog
        provider={anthropic}
        accountId="ghost@example.com"
        onClose={() => {}}
      />,
    );
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/account not found/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/this account may have been removed/i)).toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Save error path (#287)
  // ---------------------------------------------------------------------------

  it('surfaces a save error via toast.error', async () => {
    vi.mocked(api.putProviderConfig).mockRejectedValue(new Error('disk full'));

    renderDialog();
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('disk full'));
  });
});

describe('ProviderAccountDialog — an account set up before its credential (#725)', () => {
  it('asks for a credential that belongs to this account', async () => {
    const awaiting: ProviderConfig = {
      ...anthropic,
      accounts: [{ ...anthropic.accounts[0], api_key_set: false, awaiting_credential: true }],
    };
    renderWithProviders(
      <ProviderAccountDialog
        provider={awaiting}
        accountId="alice@example.com"
        onClose={() => {}}
      />,
    );

    expect(
      await screen.findByText(/set up before its credential.*alice@example\.com/i),
    ).toBeInTheDocument();
  });
});

describe('ProviderAccountDialog — the organization of a held claude.ai session (#1427)', () => {
  beforeEach(() => vi.clearAllMocks());

  const TEAM = '22222222-2222-4222-8222-222222222222';
  const PERSONAL = '33333333-3333-4333-8333-333333333333';

  function renderAccount(account: Partial<ProviderConfig['accounts'][number]>) {
    const provider: ProviderConfig = {
      ...anthropic,
      accounts: [{ ...anthropic.accounts[0], ...account }],
    };
    return renderWithProviders(
      <ProviderAccountDialog provider={provider} accountId="alice@example.com" onClose={() => {}} />,
    );
  }

  it('lists the organizations of the stored session and saves the one picked', async () => {
    vi.mocked(api.getClaudeAccountOrganizations).mockResolvedValue({
      organizations: [
        { id: TEAM, name: 'Team' },
        { id: PERSONAL, name: 'Personal' },
      ],
      organization_id: null,
      organization_required: true,
      complete: true,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderAccount({ claude_session_held: true, claude_organization_id: null });
    const dialog = await screen.findByRole('dialog');

    await userEvent.click(within(dialog).getByRole('button', { name: /load organizations/i }));
    await userEvent.selectOptions(
      await within(dialog).findByLabelText(/claude organization/i),
      PERSONAL,
    );
    await userEvent.click(within(dialog).getByRole('button', { name: /^save$/i }));

    expect(api.getClaudeAccountOrganizations).toHaveBeenCalledWith(
      'alice@example.com',
      expect.anything(),
    );
    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith(
        'anthropic',
        'alice@example.com',
        expect.objectContaining({ organization_id: PERSONAL }),
      ),
    );
  });

  it('follows the server session too, and says why the list failed', async () => {
    vi.mocked(api.getClaudeAccountOrganizations).mockRejectedValue(
      new Error('Claude rate limited; try again later'),
    );
    renderAccount({
      credential_sources: [
        {
          source_id: 'server:anthropic:env:CLAUDE_SESSION_TOKEN',
          source_type: 'env',
          source_label: 'CLAUDE_SESSION_TOKEN',
          enabled: true,
          priority: 0,
          health: 'healthy',
          available: true,
        },
      ],
    });
    const dialog = await screen.findByRole('dialog');

    await userEvent.click(within(dialog).getByRole('button', { name: /load organizations/i }));

    expect(await within(dialog).findByText(/rate limited/i)).toBeInTheDocument();
  });

  it('offers nothing for a bound account or one without a held session', async () => {
    renderAccount({ claude_session_held: true, claude_organization_id: TEAM });
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByText(/claude organization/i)).not.toBeInTheDocument();
  });

  it('picks the only organization by itself', async () => {
    vi.mocked(api.getClaudeAccountOrganizations).mockResolvedValue({
      organizations: [{ id: TEAM, name: 'Team' }],
      organization_id: null,
      organization_required: false,
      complete: false,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderAccount({ claude_session_held: true });
    const dialog = await screen.findByRole('dialog');

    await userEvent.click(within(dialog).getByRole('button', { name: /load organizations/i }));
    expect(await within(dialog).findByLabelText(/claude organization/i)).toHaveValue(TEAM);
  });

  it('says so when the session reaches no organization', async () => {
    vi.mocked(api.getClaudeAccountOrganizations).mockResolvedValue({
      organizations: [],
      organization_id: null,
      organization_required: false,
      complete: true,
    });
    renderAccount({ claude_session_held: true });
    const dialog = await screen.findByRole('dialog');

    await userEvent.click(within(dialog).getByRole('button', { name: /load organizations/i }));
    expect(await within(dialog).findByText(/reaches no organization/i)).toBeInTheDocument();
  });
});
