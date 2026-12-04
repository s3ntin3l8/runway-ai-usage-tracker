// Tests for the per-provider detail dialog (#286). Covers the master toggle,
// account-list ⋮ menu, Remove confirm flow, orphan hint, badges, and the
// "Add account" callbacks wired by the parent. The new Clear buttons (#287)
// are exercised separately in `ProviderAccountDialog.test.tsx`.

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import * as api from '@/api/endpoints';
import type { ProviderAccount, ProviderConfig } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { ProviderDetailDialog } from './ProviderDetailDialog';

vi.mock('@/api/endpoints');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

const alice: ProviderAccount = {
  account_id: 'alice@example.com',
  account_label: 'Alice',
  enabled: true,
  api_key_set: true,
  session_cookie_set: false,
  poll_interval_seconds: null,
  collection_strategies: null,
  is_orphaned: false,
};

const bob: ProviderAccount = {
  account_id: 'bob@example.com',
  account_label: 'Bob',
  enabled: false,
  api_key_set: false,
  session_cookie_set: true,
  poll_interval_seconds: 90,
  collection_strategies: null,
  is_orphaned: false,
};

const orphan: ProviderAccount = {
  account_id: 'default',
  account_label: null,
  enabled: true,
  api_key_set: true,
  session_cookie_set: false,
  poll_interval_seconds: null,
  collection_strategies: null,
  is_orphaned: true,
};

// Remove'd account — soft-archived server-side, must be fully hidden from
// the dialog (Hermes review on PR #317 round-2 re-review): not listed, no Edit/Remove
// menu, excluded from the master toggle blast radius.
const carolArchived: ProviderAccount = {
  account_id: 'carol@example.com',
  account_label: 'Carol',
  enabled: false,
  api_key_set: false,
  session_cookie_set: false,
  poll_interval_seconds: null,
  collection_strategies: null,
  is_orphaned: false,
  archived: true,
};

// A second enabled account, so the master toggle (2+ accounts only) renders.
const dave: ProviderAccount = {
  ...alice,
  account_id: 'dave@example.com',
  account_label: 'Dave',
};

const multiAccount: ProviderConfig = {
  provider_id: 'anthropic',
  name: 'Anthropic',
  enabled: true,
  api_key_set: true,
  session_cookie_set: false,
  account_label: 'Alice',
  effective_poll_interval: 60,
  default_ttl_seconds: 120,
  supports_api_key: true,
  supports_session_cookie: false,
  api_key_label: 'API key', // pragma: allowlist secret
  collection_strategies: [{ id: 'api', enabled: true }],
  supported_strategies: [{ id: 'api', enabled: true }],
  accounts: [alice, bob],
  account_count: 2,
};

const singleAccount: ProviderConfig = {
  ...multiAccount,
  accounts: [alice],
  account_count: 1,
};

const twoEnabled: ProviderConfig = {
  ...multiAccount,
  accounts: [alice, dave],
  account_count: 2,
};

const emptyProvider: ProviderConfig = {
  ...multiAccount,
  accounts: [],
  account_count: 0,
};

const orphanProvider: ProviderConfig = {
  ...multiAccount,
  // `is_orphaned` is only true when the default row has been shadowed by a
  // real sibling — the server gates the flag on a non-default sibling
  // having live data. Mirror that here so the fixture is realistic.
  accounts: [orphan, alice],
  account_count: 2,
};

function renderDialog(
  provider: ProviderConfig | null,
  props: {
    onClose?: () => void;
    onAccountDeleted?: (id: string, accountId: string) => void;
    onAddAccount?: (provider: ProviderConfig) => void;
    credentialProblems?: Record<string, string>;
  } = {},
) {
  return renderWithProviders(
    <ProviderDetailDialog
      provider={provider}
      onClose={props.onClose ?? vi.fn()}
      onAccountDeleted={props.onAccountDeleted}
      onAddAccount={props.onAddAccount}
      credentialProblems={props.credentialProblems}
    />,
  );
}

describe('ProviderDetailDialog — master enabled toggle', () => {
  beforeEach(() => vi.clearAllMocks());

  it('shows the toggle as checked when every account is enabled', async () => {
    renderDialog(twoEnabled);
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });
    expect(toggle).toBeChecked();
    expect(toggle).not.toBeDisabled();
  });

  it('shows the toggle as unchecked when any account is disabled', async () => {
    renderDialog(multiAccount);
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });
    expect(toggle).not.toBeChecked();
  });

  it('hides the toggle when no accounts are configured', async () => {
    renderDialog(emptyProvider);
    await screen.findByRole('dialog');
    expect(screen.queryByRole('switch', { name: /collect from all accounts/i })).not.toBeInTheDocument();
  });

  it('hides the toggle for a single account — the row menu pauses it instead', async () => {
    renderDialog(singleAccount);
    await screen.findByLabelText('Provider accounts');
    expect(screen.queryByRole('switch', { name: /collect from all accounts/i })).not.toBeInTheDocument();
  });

  it('hides the toggle when every account is discovered-only', async () => {
    // Discovered rows have no provider_configs row — PUT would create one
    // (Hermes review on PR #309).
    const discoveredOnly: ProviderConfig = {
      ...singleAccount,
      accounts: [{ ...alice, source: 'discovered' }],
      account_count: 1,
    };
    renderDialog(discoveredOnly);
    await screen.findByLabelText('Provider accounts');
    expect(screen.queryByRole('switch', { name: /collect from all accounts/i })).not.toBeInTheDocument();
  });

  it('never PUTs a discovered account when toggling a mixed provider', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    const mixed: ProviderConfig = {
      ...multiAccount,
      accounts: [alice, dave, { ...bob, source: 'discovered' }],
      account_count: 3,
    };
    renderDialog(mixed);
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });
    // alice + dave enabled, discovered ignored → checked; toggle only targets config rows.
    expect(toggle).toBeChecked();

    await userEvent.click(toggle);

    await waitFor(() => expect(api.putProviderConfig).toHaveBeenCalledTimes(2));
    const calls = vi.mocked(api.putProviderConfig).mock.calls;
    expect(calls).toEqual([
      ['anthropic', 'alice@example.com', { enabled: false }],
      ['anthropic', 'dave@example.com', { enabled: false }],
    ]);
    // The discovered bob id must never appear in a PUT (would create a config row).
    expect(calls.every((c) => c[1] !== 'bob@example.com')).toBe(true);
  });

  it('toggling ON fires one PUT per currently-disabled account', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderDialog(multiAccount);
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });

    await userEvent.click(toggle);

    await waitFor(() => expect(api.putProviderConfig).toHaveBeenCalled());
    // Bob was disabled → exactly one PUT, for bob, enabling him.
    const calls = vi.mocked(api.putProviderConfig).mock.calls;
    expect(calls).toHaveLength(1);
    expect(calls[0]).toEqual(['anthropic', 'bob@example.com', { enabled: true }]);
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/Anthropic · all accounts enabled/),
      ),
    );
  });

  it('toggling OFF fires one PUT per currently-enabled account', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderDialog(twoEnabled);
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });

    await userEvent.click(toggle);

    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith('anthropic', 'alice@example.com', {
        enabled: false,
      }),
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/all accounts disabled/),
      ),
    );
  });
});

describe('ProviderDetailDialog — account list + menu', () => {
  beforeEach(() => vi.clearAllMocks());

  it('allows editing discovered accounts and omits Remove until they are configured', async () => {
    const discoveredOnly: ProviderConfig = {
      ...singleAccount,
      accounts: [{ ...alice, source: 'discovered' }],
      account_count: 1,
    };
    renderDialog(discoveredOnly);
    expect(await screen.findByLabelText('Provider accounts')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /actions for alice/i }));
    expect(screen.getByRole('menuitem', { name: /edit/i })).toBeInTheDocument();
    expect(screen.queryByRole('menuitem', { name: /remove/i })).not.toBeInTheDocument();
    expect(screen.getByText('auto')).toBeInTheDocument();
  });

  it('renders one row per account with badges', async () => {
    renderDialog(multiAccount);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Alice')).toBeInTheDocument();
    expect(within(dialog).getByText('Bob')).toBeInTheDocument();
    // Alice has api_key_set=true → "key" badge.
    expect(within(dialog).getAllByText(/^key$/i).length).toBeGreaterThan(0);
    // Bob has session_cookie_set=true → "cookie" badge.
    expect(within(dialog).getAllByText(/^cookie$/i).length).toBeGreaterThan(0);
    expect(within(dialog).getByText(/^collecting$/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/^paused$/i)).toBeInTheDocument();
  });

  it('shows the key and cookie badges as critical only for an account with a credential problem', async () => {
    renderDialog(multiAccount, { credentialProblems: { 'alice@example.com': 'expired' } });
    const dialog = await screen.findByRole('dialog');

    const aliceKey = within(dialog).getByText(/^key$/i);
    expect(aliceKey).toHaveClass('text-critical');
    expect(aliceKey).toHaveAttribute('title', 'A credential is expired — see Credentials');
    // Bob's cookie credential has no known problem.
    const bobCookie = within(dialog).getByText(/^cookie$/i);
    expect(bobCookie).toHaveClass('text-ok');
    expect(bobCookie).not.toHaveAttribute('title');
  });

  it('opens the ⋮ menu and exposes Edit + Pause collection + Remove (no Archive)', async () => {
    renderDialog(singleAccount);
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for alice/i }));

    expect(await screen.findByRole('menuitem', { name: /edit/i })).toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: /pause collection/i })).toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: /remove/i })).toBeInTheDocument();
    expect(screen.queryByRole('menuitem', { name: /archive/i })).not.toBeInTheDocument();
  });

  it('portals the menu outside the dialog so its scroll area cannot clip it', async () => {
    renderDialog(singleAccount);
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for alice/i }));

    const menu = await screen.findByRole('menu');
    expect(dialog.contains(menu)).toBe(false);
  });

  it('Pause collection PUTs enabled=false for that account', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderDialog(singleAccount);
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for alice/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /pause collection/i }));

    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith('anthropic', 'alice@example.com', {
        enabled: false,
      }),
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/alice@example\.com paused/),
      ),
    );
  });

  it('Resume collection PUTs enabled=true for a paused account', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderDialog(multiAccount);
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for bob/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /resume collection/i }));

    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith('anthropic', 'bob@example.com', {
        enabled: true,
      }),
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(expect.stringMatching(/bob@example\.com resumed/)),
    );
  });

  it('shows an error toast if pausing fails', async () => {
    vi.mocked(api.putProviderConfig).mockRejectedValue(new Error('network error'));
    renderDialog(singleAccount);
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for alice/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /pause collection/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('network error'));
  });

  it('clicking Edit opens the ProviderAccountDialog for that account', async () => {
    renderDialog(multiAccount);
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for bob/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /edit/i }));

    // ProviderAccountDialog renders its own dialog with "Edit account · <name>".
    const editDialogs = await screen.findAllByRole('dialog');
    const editDialog = editDialogs.find((d) =>
      within(d).queryByText(/Edit account · Bob/),
    );
    expect(editDialog).toBeDefined();
  });

  it('clicking Remove opens the inline confirm', async () => {
    renderDialog(singleAccount);
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for alice/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /remove/i }));

    expect(within(dialog).getByText(/It leaves this list and stops collecting/)).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: /^cancel$/i })).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: /remove account/i })).toBeInTheDocument();
  });

  it('Cancel dismisses the Remove confirm without deleting', async () => {
    renderDialog(singleAccount);
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for alice/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /remove/i }));
    await userEvent.click(within(dialog).getByRole('button', { name: /^cancel$/i }));

    expect(api.deleteProviderConfig).not.toHaveBeenCalled();
    expect(within(dialog).queryByText(/It leaves this list and stops collecting/)).not.toBeInTheDocument();
  });

  it('Confirm archives via PUT by default (credential kept), surfaces onAccountDeleted', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    const onAccountDeleted = vi.fn();
    renderDialog(singleAccount, { onAccountDeleted });

    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for alice/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /remove/i }));
    expect(
      within(dialog).getByRole('checkbox', { name: /also delete the stored credential/i }),
    ).not.toBeChecked();
    await userEvent.click(within(dialog).getByRole('button', { name: /remove account/i }));

    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith('anthropic', 'alice@example.com', {
        archived: true,
      }),
    );
    expect(api.deleteProviderConfig).not.toHaveBeenCalled();
    await waitFor(() => expect(onAccountDeleted).toHaveBeenCalledWith('anthropic', 'alice@example.com'));
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/Anthropic · alice@example\.com removed/),
      ),
    );
  });

  it('Confirm with "also delete the stored credential" calls deleteProviderConfig', async () => {
    vi.mocked(api.deleteProviderConfig).mockResolvedValue({ status: 'ok' });
    renderDialog(singleAccount);

    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for alice/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /remove/i }));
    await userEvent.click(
      within(dialog).getByRole('checkbox', { name: /also delete the stored credential/i }),
    );
    expect(within(dialog).getByText(/needs its credential entered again/i)).toBeInTheDocument();
    await userEvent.click(
      within(dialog).getByRole('button', { name: /remove and delete credential/i }),
    );

    await waitFor(() =>
      expect(api.deleteProviderConfig).toHaveBeenCalledWith('anthropic', 'alice@example.com'),
    );
    expect(api.putProviderConfig).not.toHaveBeenCalled();
  });

  it('resets the credential checkbox when the confirm is cancelled and reopened', async () => {
    renderDialog(singleAccount);
    const dialog = await screen.findByRole('dialog');
    const openConfirm = async () => {
      await userEvent.click(within(dialog).getByRole('button', { name: /actions for alice/i }));
      await userEvent.click(await screen.findByRole('menuitem', { name: /remove/i }));
    };
    await openConfirm();
    await userEvent.click(
      within(dialog).getByRole('checkbox', { name: /also delete the stored credential/i }),
    );
    await userEvent.click(within(dialog).getByRole('button', { name: /^cancel$/i }));
    await openConfirm();
    expect(
      within(dialog).getByRole('checkbox', { name: /also delete the stored credential/i }),
    ).not.toBeChecked();
  });

  it('shows the orphan hint for accounts where is_orphaned=true', async () => {
    renderDialog(orphanProvider);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/no usage data — safe to remove/i)).toBeInTheDocument();
  });

  it('does not show the orphan hint when is_orphaned=false', async () => {
    renderDialog(singleAccount);
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).queryByText(/no usage data — safe to remove/i),
    ).not.toBeInTheDocument();
  });

  it('hides archived accounts from the list and the header count (Hermes #317 r2)', async () => {
    const withArchived: ProviderConfig = {
      ...multiAccount,
      accounts: [alice, carolArchived],
      account_count: 2,
    };
    renderDialog(withArchived);
    const dialog = await screen.findByRole('dialog');

    expect(within(dialog).getByText('Alice')).toBeInTheDocument();
    // Archived row fully hidden: no name, no actions menu.
    expect(within(dialog).queryByText('Carol')).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole('button', { name: /actions for carol/i }),
    ).not.toBeInTheDocument();
    // Header count reflects only visible (non-archived) accounts.
    expect(within(dialog).getByText(/1 account · poll 60s/)).toBeInTheDocument();
  });

  it('renders "Not configured" when every account is archived', async () => {
    const allArchived: ProviderConfig = {
      ...singleAccount,
      accounts: [carolArchived],
      account_count: 1,
    };
    renderDialog(allArchived);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/^Not configured$/)).toBeInTheDocument();
    expect(within(dialog).getByText(/no accounts configured/i)).toBeInTheDocument();
  });

  it('never PUTs an archived account from the master toggle (Hermes #317 r2)', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    const withArchived: ProviderConfig = {
      ...multiAccount,
      // alice enabled, carol archived+disabled — master must reflect only
      // config-visible rows (alice → checked) and PUT only alice.
      accounts: [alice, dave, carolArchived],
      account_count: 3,
    };
    renderDialog(withArchived);
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });
    expect(toggle).toBeChecked();

    await userEvent.click(toggle);

    await waitFor(() => expect(api.putProviderConfig).toHaveBeenCalledTimes(2));
    const calls = vi.mocked(api.putProviderConfig).mock.calls;
    expect(calls.map((c) => c[1])).toEqual(['alice@example.com', 'dave@example.com']);
    expect(calls.every((c) => c[1] !== 'carol@example.com')).toBe(true);
  });
});

describe('ProviderDetailDialog — Add account callbacks (#287)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('renders the enabled empty-state "Add account" CTA when onAddAccount is wired', async () => {
    const onAddAccount = vi.fn();
    renderDialog(emptyProvider, { onAddAccount });

    const dialog = await screen.findByRole('dialog');
    const addBtn = within(dialog).getByRole('button', { name: /^add account$/i });
    expect(addBtn).not.toBeDisabled();
    await userEvent.click(addBtn);
    expect(onAddAccount).toHaveBeenCalledWith(emptyProvider);
  });

  it('renders the disabled empty-state "Add account" CTA when onAddAccount is undefined', async () => {
    renderDialog(emptyProvider);

    const dialog = await screen.findByRole('dialog');
    const addBtn = within(dialog).getByRole('button', { name: /^add account$/i });
    expect(addBtn).toBeDisabled();
    expect(addBtn).toHaveAttribute('title', 'Wizard disabled');
  });

  it('renders the enabled footer "Add account" button when accounts > 0 and onAddAccount is wired', async () => {
    const onAddAccount = vi.fn();
    renderDialog(singleAccount, { onAddAccount });

    const dialog = await screen.findByRole('dialog');
    const footerAdd = within(dialog).getAllByRole('button', { name: /^add account$/i })[0]!;
    expect(footerAdd).not.toBeDisabled();
    await userEvent.click(footerAdd);
    expect(onAddAccount).toHaveBeenCalledWith(singleAccount);
  });
});

describe('ProviderDetailDialog — header description + close behavior', () => {
  beforeEach(() => vi.clearAllMocks());

  it('renders "Not configured" when account_count is 0', async () => {
    renderDialog(emptyProvider);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/^Not configured$/)).toBeInTheDocument();
  });

  it('renders "N account" (singular) when account_count is 1', async () => {
    renderDialog(singleAccount);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/1 account · poll 60s/)).toBeInTheDocument();
  });

  it('renders "N accounts" (plural) when account_count > 1', async () => {
    renderDialog(multiAccount);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/2 accounts · poll 60s/)).toBeInTheDocument();
  });

  it('resets local state (editingAccount / pendingDelete / menuFor) when dialog closes', async () => {
    const onClose = vi.fn();
    renderDialog(singleAccount, { onClose });

    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for alice/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /remove/i }));
    expect(within(dialog).getByText(/It leaves this list and stops collecting/)).toBeInTheDocument();

    // Close via Escape on the underlying dialog → ResponsiveDialog triggers onClose.
    await userEvent.keyboard('{Escape}');

    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('uses default_ttl_seconds as the poll interval fallback when effective_poll_interval is null', async () => {
    const provider: ProviderConfig = {
      ...singleAccount,
      effective_poll_interval: undefined,
      default_ttl_seconds: 90,
      account_count: 1,
    };
    renderDialog(provider);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/1 account · poll 90s/)).toBeInTheDocument();
  });

  it('renders "—" when both poll intervals are absent', async () => {
    const provider: ProviderConfig = {
      ...singleAccount,
      effective_poll_interval: undefined,
      default_ttl_seconds: undefined,
      account_count: 1,
    };
    renderDialog(provider);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/1 account · poll —/)).toBeInTheDocument();
  });
});

// #723 — the Claude family groups several providers under one card. The card
// counts every account in the family, so the dialog lists every account in the
// family too — and every account is addressed to the provider it belongs to,
// never to the family's representative.
describe('ProviderDetailDialog — the Claude family', () => {
  beforeEach(() => vi.clearAllMocks());

  const subscription: ProviderConfig = {
    ...multiAccount,
    provider_id: 'anthropic',
    name: 'Claude',
    accounts: [{ ...alice, provider_id: 'anthropic' }],
    account_count: 1,
  };

  const consoleAccount: ProviderAccount = {
    account_id: '11111111-1111-4111-8111-111111111111',
    account_label: 'API org',
    enabled: false,
    api_key_set: false,
    session_cookie_set: true,
    poll_interval_seconds: null,
    collection_strategies: null,
    is_orphaned: false,
    provider_id: 'anthropic_console',
  };

  const consoleProvider: ProviderConfig = {
    ...multiAccount,
    provider_id: 'anthropic_console',
    name: 'Console API credits',
    accounts: [consoleAccount],
    account_count: 1,
  };

  function renderFamily(
    provider: ProviderConfig = subscription,
    connections: ProviderConfig[] = [subscription, consoleProvider],
  ) {
    return renderWithProviders(
      <ProviderDetailDialog
        provider={provider}
        connections={connections}
        onClose={vi.fn()}
      />,
    );
  }

  it('lists every account in the family, each with its connection', async () => {
    renderFamily();
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Alice')).toBeInTheDocument();
    // The account the server discovered for itself belongs to the family too.
    expect(within(dialog).getByText('API org')).toBeInTheDocument();
    // Each row says which connection it belongs to.
    const list = within(dialog).getByLabelText('Provider accounts');
    expect(within(list).getByText('Subscription quotas')).toBeInTheDocument();
    expect(within(list).getByText('Console API credits')).toBeInTheDocument();
    // The card says "2 accounts" — the dialog must agree with it.
    expect(within(dialog).getByText(/2 accounts/)).toBeInTheDocument();
  });

  it('addresses every family account to the provider it belongs to', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderFamily();
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });
    // Alice is enabled, the Console account is not — toggling on writes the
    // Console account, and it must go to the Console provider.
    await userEvent.click(toggle);
    await waitFor(() => expect(api.putProviderConfig).toHaveBeenCalledTimes(1));
    expect(api.putProviderConfig).toHaveBeenCalledWith(
      'anthropic_console',
      consoleAccount.account_id,
      { enabled: true },
    );
  });

  it('saves a discovered family account under its own provider', async () => {
    vi.mocked(api.putDiscoveredAccountLabel).mockResolvedValue({ status: 'ok' });
    const discovered = { ...consoleAccount, source: 'discovered' as const };
    const discoveredConsole: ProviderConfig = {
      ...consoleProvider,
      accounts: [discovered],
      account_count: 1,
    };
    // The active connection is the subscription one — the discovered account
    // belongs to the other connection and must not be addressed to this one.
    renderFamily(subscription, [subscription, discoveredConsole]);
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for api org/i }));
    const editItem = await screen.findByRole('menuitem', { name: /edit/i });
    // A discovered account's provider is known, so Edit is available.
    expect(editItem).toHaveAttribute('aria-disabled', 'false');
    await userEvent.click(editItem);

    const input = await screen.findByLabelText(/display label/i);
    await userEvent.clear(input);
    await userEvent.type(input, 'Team wallet');
    await userEvent.click(screen.getByRole('button', { name: /^save label$/i }));

    await waitFor(() =>
      expect(api.putDiscoveredAccountLabel).toHaveBeenCalledWith(
        'anthropic_console',
        discovered.account_id,
        'Team wallet',
      ),
    );
  });
});

// An account that names a provider the dialog does not know cannot be
// addressed: the mutations already refuse to act on it rather than filing it
// under the family's representative (#795). The account dialog and the master
// toggle have to agree with them.
describe('ProviderDetailDialog — an account it cannot address (#795)', () => {
  beforeEach(() => vi.clearAllMocks());

  const subscription: ProviderConfig = {
    ...multiAccount,
    provider_id: 'anthropic',
    name: 'Claude',
    // Alice is disabled, so the master toggle has something to change on her;
    // Dave is already enabled and makes the second account the toggle needs
    // to render (it only shows for two or more).
    accounts: [
      { ...alice, enabled: false, provider_id: 'anthropic' },
      { ...dave, provider_id: 'anthropic' },
    ],
    account_count: 2,
  };

  // Names a provider that is not among the family's connections, so it cannot
  // be addressed.
  const stranger: ProviderAccount = {
    ...alice,
    account_id: 'stranger@example.com',
    account_label: 'Stranger',
    enabled: false,
    provider_id: 'mystery_provider',
  };

  const strangerConnection: ProviderConfig = {
    ...multiAccount,
    provider_id: 'mystery_connection',
    name: 'Mystery',
    accounts: [stranger],
    account_count: 1,
  };

  function renderFamily(
    provider: ProviderConfig = subscription,
    connections: ProviderConfig[] = [subscription, strangerConnection],
  ) {
    return renderWithProviders(
      <ProviderDetailDialog
        provider={provider}
        connections={connections}
        onClose={vi.fn()}
      />,
    );
  }

  it('does not open the account dialog against the family representative', async () => {
    renderFamily();
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for stranger/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /edit/i }));

    // No account dialog at all — neither the representative's account nor a
    // dead "Account not found" end.
    expect(screen.queryByText(/^Edit account ·/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Account not found/i)).not.toBeInTheDocument();
  });

  it('says why it cannot edit an account it cannot address', async () => {
    renderFamily();
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for stranger/i }));
    const editItem = await screen.findByRole('menuitem', { name: /edit/i });

    // Marked as unavailable for assistive tech, and dimmed — but still
    // clickable, because the operator is better served by an explanation than
    // by a button that swallows the click.
    expect(editItem).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(editItem);

    // The operator hears why nothing happened, instead of the menu closing
    // and leaving them to guess whether the click landed.
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        expect.stringMatching(/cannot edit stranger — its provider is not available/i),
      ),
    );
    expect(screen.queryByText(/^Edit account ·/)).not.toBeInTheDocument();
  });

  it('says why it cannot pause an account it cannot address', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderFamily();
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for stranger/i }));
    // Stranger is disabled, so the item offers Resume.
    const item = await screen.findByRole('menuitem', { name: /resume collection/i });
    expect(item).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(item);

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        expect.stringMatching(/cannot resume stranger — its provider is not available/i),
      ),
    );
    expect(api.putProviderConfig).not.toHaveBeenCalled();
  });

  it('hides the master toggle when no account is addressable', async () => {
    const onlyStranger: ProviderConfig = {
      ...multiAccount,
      provider_id: 'anthropic',
      name: 'Claude',
      accounts: [stranger],
      account_count: 1,
    };
    renderFamily(onlyStranger, [onlyStranger]);

    await screen.findByLabelText('Provider accounts');
    expect(screen.queryByRole('switch', { name: /collect from all accounts/i })).not.toBeInTheDocument();
  });

  it('names the account it could not address instead of claiming a family-wide change', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderFamily();
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });

    await userEvent.click(toggle);

    await waitFor(() => expect(api.putProviderConfig).toHaveBeenCalled());
    // Only the addressable account was written.
    expect(vi.mocked(api.putProviderConfig).mock.calls).toEqual([
      ['anthropic', 'alice@example.com', { enabled: true }],
    ]);
    // The toast names what was skipped — it does not claim all accounts changed.
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        expect.stringMatching(/1 account enabled; 1 skipped \(Stranger\)/),
      ),
    );
    expect(toast.success).not.toHaveBeenCalledWith(
      expect.stringMatching(/all accounts enabled/),
    );
  });

  it('names how many accounts the toggle changed', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderFamily(subscription, [subscription]);
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });

    await userEvent.click(toggle);

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/all accounts enabled \(1 changed\)/),
      ),
    );
  });

  it('pluralises the count it reports', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    const two: ProviderConfig = {
      ...multiAccount,
      provider_id: 'anthropic',
      name: 'Claude',
      accounts: [
        { ...alice, account_id: 'a@example.com', enabled: false, provider_id: 'anthropic' },
        { ...bob, account_id: 'b@example.com', enabled: false, provider_id: 'anthropic' },
      ],
      account_count: 2,
    };
    renderFamily(two, [two]);
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });

    await userEvent.click(toggle);

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/all accounts enabled \(2 changed\)/),
      ),
    );
  });

  it('pluralises the count in the skipped toast too', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    const two: ProviderConfig = {
      ...multiAccount,
      provider_id: 'anthropic',
      name: 'Claude',
      accounts: [
        { ...alice, account_id: 'a@example.com', enabled: false, provider_id: 'anthropic' },
        { ...bob, account_id: 'b@example.com', enabled: false, provider_id: 'anthropic' },
      ],
      account_count: 2,
    };
    renderFamily(two, [two, strangerConnection]);
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });

    await userEvent.click(toggle);

    // Two accounts changed, one could not be addressed: "2 accounts", not
    // "2 account".
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        expect.stringMatching(/2 accounts enabled; 1 skipped \(Stranger\)/),
      ),
    );
  });

  it('masks an opaque account id in the skipped toast', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    // No label, and an id that is a 64-hex credential hash: the toast must
    // show the masked form, not the raw id.
    const opaque: ProviderAccount = {
      ...stranger,
      account_id: 'a'.repeat(64),
      account_label: null,
    };
    const opaqueConnection: ProviderConfig = {
      ...multiAccount,
      provider_id: 'mystery_connection',
      name: 'Mystery',
      accounts: [opaque],
      account_count: 1,
    };
    renderFamily(subscription, [subscription, opaqueConnection]);
    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });

    await userEvent.click(toggle);

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        expect.stringMatching(/1 skipped \(aaaaaaaa…aaaa\)/),
      ),
    );
    // The raw id never reaches the toast.
    expect(toast.error).not.toHaveBeenCalledWith(
      expect.stringContaining('a'.repeat(64)),
    );
  });

  it('the master toggle speaks for the accounts it can address', async () => {
    // The reachable account is enabled; the unreachable one is not. The
    // switch is checked, and the copy says which accounts it covers — so the
    // row's "disabled" badge is not a contradiction.
    const reachable: ProviderConfig = {
      ...multiAccount,
      provider_id: 'anthropic',
      name: 'Claude',
      accounts: [
        { ...alice, enabled: true, provider_id: 'anthropic' },
        { ...dave, provider_id: 'anthropic' },
      ],
      account_count: 2,
    };
    renderFamily(reachable, [reachable, strangerConnection]);

    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });
    expect(toggle).toBeChecked();
    expect(
      screen.getByText(/every account this card can address/i),
    ).toBeInTheDocument();
  });

  it('points the master toggle at the copy that states its scope', async () => {
    const reachable: ProviderConfig = {
      ...multiAccount,
      provider_id: 'anthropic',
      name: 'Claude',
      accounts: [
        { ...alice, enabled: true, provider_id: 'anthropic' },
        { ...dave, provider_id: 'anthropic' },
      ],
      account_count: 2,
    };
    renderFamily(reachable, [reachable, strangerConnection]);

    const toggle = await screen.findByRole('switch', { name: /collect from all accounts/i });
    // The scope has to be programmatically attached, not only on screen: the
    // accessible name alone does not say which accounts the switch covers.
    const describedBy = toggle.getAttribute('aria-describedby');
    expect(describedBy).toBeTruthy();
    expect(document.getElementById(describedBy!)).toHaveTextContent(
      /every account this card can address/i,
    );
  });
});

describe('ProviderDetailDialog — an account set up before its credential (#725)', () => {
  it('says the account is waiting for a credential', async () => {
    const awaiting: ProviderAccount = {
      ...alice,
      api_key_set: false,
      awaiting_credential: true,
    };
    renderDialog({ ...singleAccount, accounts: [awaiting] });

    expect(await screen.findByText('awaiting credential')).toBeInTheDocument();
    expect(screen.getByText(/set up ahead of its credential/i)).toBeInTheDocument();
  });

  it('shows nothing for an account that has its credential', async () => {
    renderDialog(singleAccount);

    await screen.findByLabelText('Provider accounts');
    expect(screen.queryByText('awaiting credential')).not.toBeInTheDocument();
  });
});
