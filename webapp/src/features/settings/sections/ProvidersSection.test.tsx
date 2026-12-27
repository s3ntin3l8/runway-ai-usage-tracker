import { createElement } from 'react';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import type { DragEndEvent } from '@dnd-kit/core';
import type { ProviderConfig } from '@/api/types';
import { foreignError } from '@/test/foreignError';
import { renderWithProviders } from '@/test/utils';
import { ProvidersSection, reorderItems } from './ProvidersSection';
import * as api from '@/api/endpoints';

vi.mock('@/api/endpoints');

// Store dnd-kit callbacks so tests can invoke them directly.
const dndCallbacks: {
  onDragStart: (() => void) | null;
  onDragEnd: ((e: DragEndEvent) => void) | null;
  onDragCancel: (() => void) | null;
} = { onDragStart: null, onDragEnd: null, onDragCancel: null };
vi.mock('@dnd-kit/core', async () => {
  const actual = await vi.importActual<typeof import('@dnd-kit/core')>('@dnd-kit/core');
  return {
    ...actual,
    DndContext: vi.fn(({ children, onDragStart, onDragEnd, onDragCancel, ...props }: any) => {
      dndCallbacks.onDragStart = onDragStart;
      dndCallbacks.onDragEnd = onDragEnd;
      dndCallbacks.onDragCancel = onDragCancel;
      return createElement(actual.DndContext, { ...props, onDragStart, onDragEnd, onDragCancel }, children);
    }).mockName('DndContext'),
  };
});

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

const provider = (o: Partial<ProviderConfig> = {}): ProviderConfig => ({
  provider_id: 'claude',
  name: 'Claude',
  enabled: true,
  api_key_set: true,
  session_cookie_set: false,
  account_label: 'Work',
  effective_poll_interval: 60,
  supports_api_key: true,
  supports_session_cookie: false,
  api_key_label: 'API key', // pragma: allowlist secret
  collection_strategies: [{ id: 'api', enabled: true }],
  // Existing single-account users have one row under `accounts` keyed by
  // `account_id="default"`; the grid renders that account as a card.
  accounts: [
    {
      account_id: 'default',
      account_label: 'Work',
      enabled: true,
      api_key_set: true,
      session_cookie_set: false,
      poll_interval_seconds: null,
      collection_strategies: [{ id: 'api', enabled: true }],
      is_orphaned: false,
    },
  ],
  account_count: 1,
  ...o,
});

// Provider settings multi-account grid tests.

describe('ProvidersSection', () => {
  beforeEach(() => vi.clearAllMocks());

  it('reorders items by id while preserving their data', () => {
    const items = [
      { id: 'api', enabled: true },
      { id: 'web', enabled: false },
    ];
    expect(reorderItems(items, 'api', 'web')).toEqual([
      { id: 'web', enabled: false },
      { id: 'api', enabled: true },
    ]);
  });

  const renderV2 = (ui: React.ReactElement) =>
    renderWithProviders(ui, { route: '/settings/providers' });

  it('renders the empty state when no providers are configured', async () => {
    // `/provider-configs` enumerates the registry on every fresh install,
    // so the response carries N providers all with `account_count: 0`.
    // Mocking `{ providers: [] }` would pin a shape the server never
    // produces (Hermes round-2).
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({ account_count: 0, accounts: [] })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('No providers configured')).toBeInTheDocument();
    expect(screen.getByText(/add your first provider/i)).toBeInTheDocument();
    // Exactly one Add provider affordance on a fresh install: the
    // EmptyState's own button. The sticky footer Add is gated on
    // `hasAnyConfig` (ProvidersSection.tsx:340) and stays hidden here so
    // users don't see two identical CTAs.
    expect(screen.getAllByRole('button', { name: /add provider/i })).toHaveLength(1);
  });

  it('surfaces pending credential assignment above the provider list', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [provider()] });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [
        {
          sidecar_id: 'laptop',
          provider_id: 'antigravity',
          credential_origin: 'path:/auth.json',
          first_seen: null,
          last_seen: null,
          quota_preview: [],
        },
        {
          sidecar_id: 'desktop',
          provider_id: 'antigravity',
          credential_origin: 'path:/other-auth.json',
          first_seen: null,
          last_seen: null,
          quota_preview: [],
        },
      ],
      counts_by_sidecar: { laptop: 1, desktop: 1 },
    });
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Credentials need an account')).toBeInTheDocument();
    expect(screen.getByText(/2 discovered credentials could not be matched to a stable identity/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /assign accounts/i })).toBeInTheDocument();
  });

  it('refreshes the Settings assignment banner after a credential is tagged', async () => {
    const pending = {
      sidecar_id: 'laptop',
      provider_id: 'antigravity',
      credential_origin: 'path:/auth.json',
      first_seen: null,
      last_seen: null,
      quota_preview: [],
    };
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({
          provider_id: 'antigravity',
          name: 'Antigravity',
          accounts: [
            {
              account_id: 'alice@example.com',
              account_label: 'Alice',
              enabled: true,
              api_key_set: false,
              session_cookie_set: false,
              poll_interval_seconds: null,
              collection_strategies: null,
              is_orphaned: false,
            },
          ],
        }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    let tagSubmitted = false;
    vi.mocked(api.fetchUntaggedCredentials).mockImplementation(async () => {
      if (tagSubmitted) return { items: [], counts_by_sidecar: { laptop: 0 } };
      return { items: [pending], counts_by_sidecar: { laptop: 1 } };
    });
    vi.mocked(api.tagCredential).mockImplementation(async () => {
      tagSubmitted = true;
      return { status: 'ok' };
    });
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    renderV2(<ProvidersSection />);

    await user.click(await screen.findByRole('button', { name: /assign accounts/i }));
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText(/path:\/auth\.json/);
    await user.click(within(dialog).getByRole('combobox'));
    await user.click(await screen.findByText('Alice · alice@example.com'));
    await user.click(within(dialog).getByRole('button', { name: /^tag$/i }));

    await waitFor(() => expect(api.tagCredential).toHaveBeenCalled());
    await waitFor(() =>
      expect(screen.queryByText('Credentials need an account')).not.toBeInTheDocument(),
    );
  });

  it('renders a card per provider with the N accounts subtitle', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({ provider_id: 'claude', name: 'Claude', account_count: 1 }),
        provider({
          provider_id: 'openrouter',
          name: 'OpenRouter',
          account_count: 3,
          accounts: [
            { account_id: 'default', account_label: 'A', enabled: true, api_key_set: true, session_cookie_set: false, poll_interval_seconds: null, collection_strategies: null, is_orphaned: false },
            { account_id: 'alice@example.com', account_label: 'Alice', enabled: true, api_key_set: true, session_cookie_set: false, poll_interval_seconds: null, collection_strategies: null, is_orphaned: false },
            { account_id: 'bob@example.com', account_label: 'Bob', enabled: false, api_key_set: false, session_cookie_set: false, poll_interval_seconds: null, collection_strategies: null, is_orphaned: false },
          ],
        }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Claude')).toBeInTheDocument();
    // Subtitle line embeds the count + poll in a single <p>; use a function
    // matcher so it finds the substring within the surrounding text node.
    expect(screen.getByText((_, node) => node?.textContent?.startsWith('1 account · ') ?? false)).toBeInTheDocument();
    expect(screen.getByText((_, node) => node?.textContent?.startsWith('3 accounts · ') ?? false)).toBeInTheDocument();
  });

  it('shows the key badge as critical when its credential is rejected, ok otherwise', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({ provider_id: 'claude', name: 'Claude' }),
        provider({ provider_id: 'openrouter', name: 'OpenRouter' }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.fetchCredentialInventory).mockResolvedValue({
      providers: [
        {
          provider_id: 'claude',
          name: 'Claude',
          accounts: [
            { provider_id: 'claude', account_id: 'default', status: 'invalid', identity_pending: false, sources: [] },
          ],
        },
        {
          provider_id: 'openrouter',
          name: 'OpenRouter',
          accounts: [
            { provider_id: 'openrouter', account_id: 'default', status: 'valid', identity_pending: false, sources: [] },
          ],
        },
      ],
      machines: [],
      unmapped_count: 0,
      rule_count: 0,
      pending_usage_events: 0,
    });
    renderV2(<ProvidersSection />);

    await screen.findByText('Claude');
    const keyBadges = await screen.findAllByText('key');
    await waitFor(() => {
      const variants = screen.getAllByText('key').map((el) => el.className);
      expect(variants.filter((c) => c.includes('text-critical'))).toHaveLength(1);
      expect(variants.filter((c) => c.includes('text-ok'))).toHaveLength(1);
    });
    expect(keyBadges).toHaveLength(2);
    expect(screen.getByTitle('A credential is invalid — see Credentials')).toBeInTheDocument();
  });

  it('marks a provider whose accounts are all archived as archived, not unconfigured', async () => {
    // The operator retired this provider: it is set up, just closed. The card
    // must not claim "Not configured" while the same provider is listed
    // below under "Archived accounts" with a Restore action.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider(),
        provider({
          provider_id: 'kimi_coding',
          name: 'Kimi Coding',
          account_count: 0,
          archived_count: 1,
          accounts: [
            { account_id: 'old@example.com', account_label: 'Old', enabled: false, archived: true },
          ],
        }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    // The name shows twice: on the provider card and on its row in the
    // archived-accounts list below.
    expect((await screen.findAllByText('Kimi Coding')).length).toBe(2);
    expect(
      screen.getByText((_, node) => node?.textContent?.startsWith('Archived · 1 account') ?? false),
    ).toBeInTheDocument();
    expect(screen.queryByText('Not configured')).not.toBeInTheDocument();
    // The card badge reads "archived" (the archived-account list below uses
    // the capitalized "Archived" badge for the account row).
    expect(screen.getByText('archived')).toBeInTheDocument();
    expect(screen.queryByText('unconfigured')).not.toBeInTheDocument();
    // The account is still restorable from the archived list.
    expect(screen.getByText('Archived accounts (1)')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Restore' })).toBeInTheDocument();
  });

  it('does not call a deployment with only a retired provider unconfigured', async () => {
    // The fresh-install empty state ("No providers configured") is wrong for a
    // deployment whose only provider was archived: it is set up, just closed.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({
          provider_id: 'kimi_coding',
          name: 'Kimi Coding',
          account_count: 0,
          archived_count: 1,
          accounts: [
            { account_id: 'old@example.com', account_label: 'Old', enabled: false, archived: true },
          ],
        }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    expect((await screen.findAllByText('Kimi Coding')).length).toBe(2);
    expect(screen.queryByText('No providers configured')).not.toBeInTheDocument();
  });

  it('shows archived accounts separately and restores the existing row', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 1,
        archived_count: 1,
        accounts: [
          { account_id: 'live@example.com', account_label: 'Live', enabled: true, archived: false },
          { account_id: 'old@example.com', account_label: 'Old', enabled: false, archived: true },
        ],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Archived accounts (1)')).toBeInTheDocument();
    expect(screen.getByText((_, node) => node?.textContent?.startsWith('1 account · ') ?? false)).toBeInTheDocument();
    expect(screen.getByText('collecting')).toBeInTheDocument();
    expect(screen.getByText('Archived')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Restore' }));
    await waitFor(() => expect(api.putProviderConfig).toHaveBeenCalledWith(
      'claude', 'old@example.com', { archived: false },
    ));
  });

  it('shows the error when restoring an archived account fails', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 1,
        archived_count: 1,
        accounts: [
          { account_id: 'old@example.com', account_label: 'Old', enabled: false, archived: true },
        ],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.putProviderConfig).mockRejectedValue(foreignError('Server refused the restore'));
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Archived accounts (1)')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Restore' }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Server refused the restore'));
  });

  it('lists a merged-away account with the account it became', async () => {
    // The merge moved alice's history and her credential to bob: alice holds
    // nothing and is not an account any more, so the operator is told where
    // she went instead of watching her disappear.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 1,
        accounts: [
          { account_id: 'bob@example.com', account_label: 'Bob', enabled: true, archived: false },
        ],
        merged_accounts: [
          {
            account_id: 'alice@example.com',
            destination_account_id: 'bob@example.com',
            merged_at: '2026-10-20T10:00:00+00:00',
          },
        ],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Merged accounts (1)')).toBeInTheDocument();
    // The row names both accounts: the one that was merged away, and where
    // it ended up (bob's label, not his raw id).
    expect(screen.getByText('alice@example.com → Bob')).toBeInTheDocument();
    expect(screen.getByText('Merged')).toBeInTheDocument();
  });

  it('keeps a merged-away account out of the archived list', async () => {
    // The merge retired the account — it was not archived, and it cannot be
    // restored (the API refuses it). So it is listed once, under "Merged
    // accounts", with no Restore action.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 1,
        archived_count: 1,
        accounts: [
          { account_id: 'bob@example.com', account_label: 'Bob', enabled: true, archived: false },
          {
            account_id: 'alice@example.com',
            account_label: 'Alice',
            enabled: false,
            archived: true,
            merged_into: 'bob@example.com',
          },
        ],
        merged_accounts: [
          {
            account_id: 'alice@example.com',
            destination_account_id: 'bob@example.com',
            merged_at: '2026-10-20T10:00:00+00:00',
          },
        ],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Merged accounts (1)')).toBeInTheDocument();
    expect(screen.queryByText('Archived accounts (1)')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Restore' })).not.toBeInTheDocument();
  });

  it('offers the permanent delete of an empty leftover row on the merged card', async () => {
    // The leftover row of a merged-away account cannot be restored, but an
    // empty one can still be cleaned up — the merged card keeps that action.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 1,
        accounts: [
          { account_id: 'bob@example.com', account_label: 'Bob', enabled: true, archived: false },
          {
            account_id: 'alice@example.com',
            account_label: 'Alice',
            enabled: false,
            archived: true,
            merged_into: 'bob@example.com',
            has_usage_events: false,
          },
        ],
        merged_accounts: [
          {
            account_id: 'alice@example.com',
            destination_account_id: 'bob@example.com',
            merged_at: '2026-10-20T10:00:00+00:00',
          },
        ],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.deleteProviderConfig).mockResolvedValue({ status: 'ok' });
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Merged accounts (1)')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Delete permanently' }));
    expect(screen.getByText('Permanently delete this empty account?')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Delete permanently' }));
    await waitFor(() => expect(api.deleteProviderConfig).toHaveBeenCalledWith(
      'claude', 'alice@example.com', true,
    ));
  });

  it('offers the un-merge of a merged-away account', async () => {
    // The merge was a mistake: the un-merge puts alice's history and her
    // credential back. The preview says what goes back — and what does not.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 1,
        accounts: [
          { account_id: 'bob@example.com', account_label: 'Bob', enabled: true, archived: false },
        ],
        merged_accounts: [
          {
            account_id: 'alice@example.com',
            destination_account_id: 'bob@example.com',
            merged_at: '2026-10-20T10:00:00+00:00',
          },
        ],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.previewAccountUnmerge).mockResolvedValue({
      provider_id: 'claude',
      source_account_id: 'alice@example.com',
      destination_account_id: 'bob@example.com',
      rows: { usage_events: 12 },
      credential_sources: ['sidecar:dev-01:claude'],
      credential_tags: 0,
      contributions: 1,
      config: 'archived',
      total_collisions: 0,
      rows_in_the_way: {},
      not_restored: ['the stored API key / session cookie the merge wiped'],
    });
    vi.mocked(api.unmergeProviderAccount).mockResolvedValue({ status: 'unmerged' } as never);
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Merged accounts (1)')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Unmerge' }));

    expect(await screen.findByText(/Back to this account: 12 usage events/)).toBeInTheDocument();
    expect(screen.getByText(/Not restored:/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Unmerge' }));

    await waitFor(() => expect(api.unmergeProviderAccount).toHaveBeenCalledWith(
      'claude', 'alice@example.com', false, 0,
    ));
  });

  it('asks the operator to acknowledge the rows that got in the way', async () => {
    // An account recreated under the same id holds a row that would collide
    // with a row the merge moved. The un-merge must not drop it silently.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 1,
        accounts: [
          { account_id: 'bob@example.com', account_label: 'Bob', enabled: true, archived: false },
        ],
        merged_accounts: [
          {
            account_id: 'alice@example.com',
            destination_account_id: 'bob@example.com',
            merged_at: '2026-10-20T10:00:00+00:00',
          },
        ],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.previewAccountUnmerge).mockResolvedValue({
      provider_id: 'claude',
      source_account_id: 'alice@example.com',
      destination_account_id: 'bob@example.com',
      rows: { latest_usage: 1 },
      credential_sources: [],
      credential_tags: 0,
      contributions: 0,
      config: 'archived',
      total_collisions: 1,
      rows_in_the_way: { latest_usage: 1 },
      not_restored: [],
    });
    vi.mocked(api.unmergeProviderAccount).mockResolvedValue({ status: 'unmerged' } as never);
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Merged accounts (1)')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Unmerge' }));

    const confirm = await screen.findByRole('button', { name: 'Unmerge' });
    expect(confirm).toBeDisabled();
    expect(screen.getByText(/1 row that got in the way/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('checkbox'));
    await userEvent.click(screen.getByRole('button', { name: 'Unmerge' }));

    await waitFor(() => expect(api.unmergeProviderAccount).toHaveBeenCalledWith(
      'claude', 'alice@example.com', true, 1,
    ));
  });

  it('explains why a merge that cannot be reversed cannot be', async () => {
    // A merge performed before the merge kept a journal has nothing to
    // reverse. The panel says so in place, instead of offering a confirm
    // that would fail.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 1,
        accounts: [
          { account_id: 'bob@example.com', account_label: 'Bob', enabled: true, archived: false },
        ],
        merged_accounts: [
          {
            account_id: 'alice@example.com',
            destination_account_id: 'bob@example.com',
            merged_at: '2026-10-20T10:00:00+00:00',
          },
        ],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.previewAccountUnmerge).mockRejectedValue(
      foreignError('This merge cannot be reversed: it was recorded before the merge kept a journal.'),
    );
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Merged accounts (1)')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Unmerge' }));

    expect(await screen.findByText(/cannot be reversed/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Unmerge' })).not.toBeInTheDocument();
  });

  it('renders no merged section when nothing was merged', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [provider()] });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Claude')).toBeInTheDocument();
    expect(screen.queryByText(/^Merged accounts/)).not.toBeInTheDocument();
  });

  it('offers permanent deletion only for empty archived accounts', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 0,
        archived_count: 2,
        accounts: [
          {
            account_id: 'empty@example.com',
            account_label: 'Empty duplicate',
            enabled: false,
            archived: true,
            has_usage_events: false,
          },
          {
            account_id: 'history@example.com',
            account_label: 'Has history',
            enabled: false,
            archived: true,
            has_usage_events: true,
          },
        ],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.deleteProviderConfig).mockResolvedValue({ status: 'permanently_deleted' });
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Archived accounts (2)')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Delete permanently' })).toHaveLength(1);
    await userEvent.click(screen.getByRole('button', { name: 'Delete permanently' }));
    expect(screen.getByText('Permanently delete this empty account?')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Delete permanently' }));
    await waitFor(() =>
      expect(api.deleteProviderConfig).toHaveBeenCalledWith(
        'claude',
        'empty@example.com',
        true,
      ),
    );
  });

  it('cancels the permanent deletion confirmation', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 0,
        archived_count: 1,
        accounts: [{
          account_id: 'empty@example.com',
          account_label: 'Empty duplicate',
          enabled: false,
          archived: true,
          has_usage_events: false,
        }],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await userEvent.click(await screen.findByRole('button', { name: 'Delete permanently' }));
    expect(screen.getByText('Permanently delete this empty account?')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(screen.queryByText('Permanently delete this empty account?')).not.toBeInTheDocument();
    expect(api.deleteProviderConfig).not.toHaveBeenCalled();
  });

  it.each([
    [foreignError('Server rejected deletion'), 'Server rejected deletion'],
    ['unexpected failure', 'Could not delete account'],
  ])('shows a useful error when permanent deletion fails', async (error, message) => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({
        account_count: 0,
        archived_count: 1,
        accounts: [{
          account_id: 'empty@example.com',
          account_label: 'Empty duplicate',
          enabled: false,
          archived: true,
          has_usage_events: false,
        }],
      })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.deleteProviderConfig).mockRejectedValue(error);
    renderV2(<ProvidersSection />);

    await userEvent.click(await screen.findByRole('button', { name: 'Delete permanently' }));
    await userEvent.click(screen.getByRole('button', { name: 'Delete permanently' }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(message));
  });

  it('opens the detail dialog when a provider card is clicked', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [provider()] });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await userEvent.click(await screen.findByText('Claude'));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Claude')).toBeInTheDocument();
    // The default account row is rendered.
    expect(within(dialog).getByText('Work')).toBeInTheDocument();
  });

  it('shows the orphan hint for account_id="default" rows without live data when a live sibling exists', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({
          // Server contract: is_orphaned is only true when the default row
          // is shadowed by a sibling with live data. Mirror that here.
          accounts: [
            {
              account_id: 'default',
              account_label: null,
              enabled: true,
              api_key_set: false,
              session_cookie_set: false,
              poll_interval_seconds: null,
              collection_strategies: null,
              is_orphaned: true,
            },
            {
              account_id: 'alice@example.com',
              account_label: 'Alice',
              enabled: true,
              api_key_set: true,
              session_cookie_set: false,
              poll_interval_seconds: null,
              collection_strategies: null,
              is_orphaned: false,
            },
          ],
          account_count: 2,
        }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await userEvent.click(await screen.findByText('Claude'));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/no usage data — safe to remove/i)).toBeInTheDocument();
  });

  it('does not show the orphan hint for default rows that have live data', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({
          accounts: [
            {
              account_id: 'default',
              account_label: null,
              enabled: true,
              api_key_set: true,
              session_cookie_set: false,
              poll_interval_seconds: null,
              collection_strategies: null,
              is_orphaned: false, // <-- live data present, server flipped the flag
            },
          ],
        }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await userEvent.click(await screen.findByText('Claude'));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByText(/no usage data — safe to remove/i)).not.toBeInTheDocument();
  });

  it('does not show the orphan hint for non-default rows without live data', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({
          accounts: [
            {
              account_id: 'alice@example.com', // not "default"
              account_label: 'New account',
              enabled: true,
              api_key_set: true,
              session_cookie_set: false,
              poll_interval_seconds: null,
              collection_strategies: null,
              is_orphaned: false, // <-- only `default` rows can be orphaned
            },
          ],
        }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await userEvent.click(await screen.findByText('Claude'));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByText(/no usage data — safe to remove/i)).not.toBeInTheDocument();
  });

  it('removes an account when the user confirms', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [provider()] });
    vi.mocked(api.deleteProviderConfig).mockResolvedValue({ status: 'ok' });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await userEvent.click(await screen.findByText('Claude'));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /actions for work/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /remove/i }));
    // Opting into clearing the credential takes the DELETE path; the default
    // archives with a PUT (covered in ProviderDetailDialog.test.tsx).
    await userEvent.click(
      within(dialog).getByRole('checkbox', { name: /also delete the stored credential/i }),
    );
    await userEvent.click(within(dialog).getByRole('button', { name: /remove and delete credential/i }));

    await waitFor(() => expect(api.deleteProviderConfig).toHaveBeenCalledWith('claude', 'default'));
  });

  it('opens the wizard when Add provider is clicked (#287)', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [provider()] });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    const addBtn = await screen.findByRole('button', { name: /add provider/i });
    await userEvent.click(addBtn);

    // Wizard opens at step 1 with the provider catalog visible — find the
    // step-1 heading ("Add provider · step 1 of 3").
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(await screen.findByText(/Add provider · step 1 of 3/)).toBeInTheDocument();
  });

  it('opens the wizard pre-scoped when Add account is clicked in the detail dialog (#287)', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [provider()] });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await userEvent.click(await screen.findByText('Claude'));
    const detail = await screen.findByRole('dialog');
    await userEvent.click(within(detail).getByRole('button', { name: /add account/i }));

    // Pre-scoped: the wizard skips step 1 and shows step 2 (Credentials)
    // directly. The dialog title is set via Radix Dialog.Title so we can
    // locate it by its accessible name.
    const wizard = await screen.findByRole('dialog');
    expect(wizard).toHaveAccessibleName(/Add account · Claude · step 2 of 3/);
  });

  it('filters the grid by the search input', async () => {
    // Search input only renders when there are >5 providers (UI hides it for
    // small lists to reduce noise). Six providers triggers the filter row.
    const sixProviders = [
      provider({ provider_id: 'p1', name: 'Alpha' }),
      provider({ provider_id: 'p2', name: 'Bravo' }),
      provider({ provider_id: 'p3', name: 'Charlie' }),
      provider({ provider_id: 'p4', name: 'Delta' }),
      provider({ provider_id: 'p5', name: 'Echo' }),
      provider({ provider_id: 'openrouter', name: 'OpenRouter' }),
    ];
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: sixProviders });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await screen.findByText('Alpha');
    const search = screen.getByLabelText(/search providers/i);
    await userEvent.type(search, 'open');
    expect(screen.queryByText('Alpha')).not.toBeInTheDocument();
    expect(screen.getByText('OpenRouter')).toBeInTheDocument();
  });

  it('keeps an open detail dialog in sync after an invalidate (#294 Bug 2A)', async () => {
    // Initial snapshot: one enabled account.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [provider({ provider_id: 'gemini', name: 'Gemini', account_count: 1 })],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderV2(<ProvidersSection />);

    await userEvent.click(await screen.findByText('Gemini'));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('collecting')).toBeInTheDocument();

    // Pause fires putProviderConfig, which invalidates provider-configs.
    // Second fetch returns the updated (disabled) snapshot.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({
          provider_id: 'gemini',
          name: 'Gemini',
          account_count: 1,
          accounts: [
            {
              account_id: 'default',
              account_label: null,
              enabled: false,
              api_key_set: true,
              session_cookie_set: false,
              poll_interval_seconds: null,
              collection_strategies: null,
              is_orphaned: false,
            },
          ],
        }),
      ],
    });

    await userEvent.click(within(dialog).getByRole('button', { name: /^actions for/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /pause collection/i }));
    await waitFor(() => expect(api.putProviderConfig).toHaveBeenCalled());
    // Dialog derives from configs.data each render — must re-sync to paused.
    await waitFor(() => expect(within(dialog).getByText('paused')).toBeInTheDocument());
    expect(within(dialog).queryByText('collecting')).not.toBeInTheDocument();
  });

  it('shows an "auto" badge for discovered-only accounts (#294 Bug 3)', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({
          provider_id: 'antigravity',
          name: 'Antigravity',
          account_count: 1,
          accounts: [
            {
              account_id: 'user@example.com',
              account_label: 'user@example.com',
              enabled: true,
              api_key_set: false,
              session_cookie_set: false,
              poll_interval_seconds: null,
              collection_strategies: null,
              is_orphaned: false,
              source: 'discovered',
            },
          ],
        }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    expect(await screen.findByText('Antigravity')).toBeInTheDocument();
    // Discovered-only → "auto", never "unconfigured".
    expect(screen.getByText('auto')).toBeInTheDocument();
    expect(screen.queryByText('unconfigured')).not.toBeInTheDocument();
  });

  it('opens the per-account edit dialog and saves via putProviderConfig', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [provider()] });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await userEvent.click(await screen.findByText('Claude'));
    const detail = await screen.findByRole('dialog');
    await userEvent.click(within(detail).getByRole('button', { name: /actions for work/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /^edit$/i }));

    const accountDialog = await screen.findByRole('dialog');
    // The account dialog's title includes the display name.
    expect(within(accountDialog).getByText(/edit account · work/i)).toBeInTheDocument();
  });

  it('persists provider reorder via putDashboardLayout on drag end (#286)', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({ provider_id: 'a', name: 'Alpha' }),
        provider({ provider_id: 'b', name: 'Bravo' }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({
      provider_order: ['a', 'b'],
      account_order: ['a:default'],
      card_orders: {},
    });
    vi.mocked(api.putDashboardLayout).mockResolvedValue({ status: 'ok' });
    renderV2(<ProvidersSection />);

    await screen.findByText('Alpha');

    // The mocked DndContext captures the onDragEnd callback. Simulate a drop
    // that moves 'a' past 'b' → expect the reordered list and the PUT body.
    expect(dndCallbacks.onDragEnd).not.toBeNull();
    dndCallbacks.onDragEnd!({
      active: { id: 'a' } as DragEndEvent['active'],
      over: { id: 'b' } as DragEndEvent['over'],
    } as DragEndEvent);

    await waitFor(() =>
      expect(api.putDashboardLayout).toHaveBeenCalledWith({
        provider_order: ['b', 'a'],
      }),
    );
  });

  it('does not call putDashboardLayout when drag ends on the same card (#286)', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [provider()] });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await screen.findByText('Claude');

    dndCallbacks.onDragEnd!({
      active: { id: 'claude' } as DragEndEvent['active'],
      over: { id: 'claude' } as DragEndEvent['over'],
    } as DragEndEvent);

    expect(api.putDashboardLayout).not.toHaveBeenCalled();
  });

  it('does not render the search input when there are ≤5 providers (#286)', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({
      providers: [
        provider({ provider_id: 'p1', name: 'Alpha' }),
        provider({ provider_id: 'p2', name: 'Bravo' }),
      ],
    });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderV2(<ProvidersSection />);

    await screen.findByText('Alpha');
    expect(screen.queryByLabelText(/search providers/i)).not.toBeInTheDocument();
  });
});

describe('ProvidersSection Add provider placement', () => {
  const originalMatchMedia = window.matchMedia;
  let desktop = false;
  beforeEach(() => {
    vi.clearAllMocks();
    desktop = false;
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: desktop, // the lg breakpoint: desktop above it, the phone layout below
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }));
  });
  afterEach(() => {
    window.matchMedia = originalMatchMedia;
  });

  it('floats Add provider above the bottom navigation and keeps the last row clear', async () => {
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [provider()] });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderWithProviders(<ProvidersSection />, { route: '/settings/providers' });

    const add = await screen.findByRole('button', { name: /add provider/i });
    // At `bottom-4` the bottom navigation, painted later at the same z-index,
    // took every tap; the button sits above the space AppShell reserves for it.
    expect(add.className).toContain('bottom-[calc(5rem+env(safe-area-inset-bottom))]');
    expect(add.className).not.toContain('bottom-4');
    expect(screen.getByTestId('add-provider-spacer')).toBeInTheDocument();
  });

  it('keeps Add provider inline on desktop, with no spacer', async () => {
    desktop = true;
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [provider()] });
    vi.mocked(api.getDashboardLayout).mockResolvedValue({ provider_order: [], account_order: [], card_orders: {} });
    renderWithProviders(<ProvidersSection />, { route: '/settings/providers' });

    const add = await screen.findByRole('button', { name: /add provider/i });
    expect(add).toHaveClass('self-start');
    expect(add.className).not.toContain('fixed');
    expect(screen.queryByTestId('add-provider-spacer')).not.toBeInTheDocument();
  });
});
