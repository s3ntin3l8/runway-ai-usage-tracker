// Tests for the AddProviderWizard — the actual UX (debounced preview, 409
// collision handling, save body shape, Clear buttons) rather than the
// open/close flow (which is exercised in ProvidersSection.test.tsx).
//
// These tests stub `previewAccount` directly so the debounce timing is
// deterministic and the 409 path is reachable.

import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import { ApiError } from '@/api/client';
import * as api from '@/api/endpoints';
import type { ProviderAccount, ProviderConfig } from '@/api/types';
import { foreignError } from '@/test/foreignError';
import { renderWithProviders } from '@/test/utils';
import { AddProviderWizard } from './AddProviderWizard';

vi.mock('@/api/endpoints');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

const anthropicAccount: ProviderAccount = {
  account_id: 'alice@example.com',
  account_label: 'Alice',
  enabled: true,
  api_key_set: true,
  session_cookie_set: false,
  poll_interval_seconds: null,
  collection_strategies: null,
  is_orphaned: false,
};

const anthropicProvider: ProviderConfig = {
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
  supported_strategies: [{ id: 'web', enabled: true }],
  collection_strategies: [{ id: 'web', enabled: true }],
  accounts: [anthropicAccount],
  account_count: 1,
};

const existingMap = new Map<string, Set<string>>([
  ['anthropic', new Set(['alice@example.com'])],
]);

function renderWizard() {
  return renderWithProviders(
    <AddProviderWizard
      providers={[anthropicProvider]}
      existingAccountIdsByProvider={existingMap}
      onClose={() => {}}
    />,
  );
}

function renderPreScopedWizard() {
  return renderWithProviders(
    <AddProviderWizard
      preScopedProvider={anthropicProvider}
      providers={[anthropicProvider]}
      existingAccountIdsByProvider={existingMap}
      onClose={() => {}}
    />,
  );
}

describe('AddProviderWizard', () => {
  beforeEach(() => vi.clearAllMocks());

  it('saves the selected OpenCode workspace ID', async () => {
    const opencode: ProviderConfig = {
      ...anthropicProvider,
      provider_id: 'opencode',
      name: 'OpenCode',
      supports_api_key: true,
    };
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'open@example.com',
      suggested_label: 'open@example.com',
      label_source: 'email',
      already_exists: false,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });

    renderWithProviders(
      <AddProviderWizard
        preScopedProvider={opencode}
        providers={[opencode]}
        existingAccountIdsByProvider={new Map()}
        onClose={() => {}}
      />,
    );
    await userEvent.type(screen.getByLabelText(/API key/i), 'oc_sk_test'); // pragma: allowlist secret
    await waitFor(() => expect(screen.getByText(/open@example\.com/)).toBeInTheDocument());
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    await userEvent.type(screen.getByLabelText(/OpenCode workspace ID/i), ' workspace-42 ');
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(api.putProviderConfig).toHaveBeenCalledWith(
      'opencode',
      'open@example.com',
      expect.objectContaining({ opencode_workspace_id: 'workspace-42' }),
    );
  });

  it('debounces the preview call and passes the typed credential', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'bob@example.com',
      suggested_label: 'bob@example.com',
      label_source: 'email',
      already_exists: false,
    });

    renderWizard();
    await userEvent.click(await screen.findByText('Anthropic'));

    // User types into the api_key field — preview must NOT fire immediately.
    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-ant-new');
    expect(api.previewAccount).not.toHaveBeenCalled();

    // After the 300ms debounce the call fires once with the typed credential.
    await waitFor(() =>
      expect(api.previewAccount).toHaveBeenCalledTimes(1),
    );
    expect(api.previewAccount).toHaveBeenCalledWith(
      {
        provider_id: 'anthropic',
        api_key: 'sk-ant-new', // pragma: allowlist secret
      },
      expect.objectContaining({ aborted: false }),
    );
  });

  it('shows the error when the preview fails', async () => {
    vi.mocked(api.previewAccount).mockRejectedValue(foreignError('Could not reach the provider'));

    renderWizard();
    await userEvent.click(await screen.findByText('Anthropic'));
    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-ant-new');

    await waitFor(() =>
      expect(screen.getByText('Could not reach the provider')).toBeInTheDocument(),
    );
  });

  it('keeps the last credential winning when multiple debounced fetches land (#287)', async () => {
    // Fake timers let us pace the 300ms debounce deterministically. Each
    // typed value gets its own preview call once the debounce flushes —
    // two distinct values typed with a debounce window between them
    // produce two API calls; the wizard's AbortController keeps the
    // last response.
    vi.useFakeTimers({ shouldAdvanceTime: true });

    let call = 0;
    vi.mocked(api.previewAccount).mockImplementation(async () => {
      const n = ++call;
      // Resolve the first call late, the second call early — simulates a
      // user who types fast: the in-flight first call resolves AFTER the
      // second has already started.
      await new Promise((r) => setTimeout(r, n === 1 ? 80 : 0));
      return {
        suggested_account_id: `typing-${n}@example.com`,
        suggested_label: `typing-${n}@example.com`,
        label_source: 'email',
        already_exists: false,
      };
    });

    renderWizard();
    await userEvent.click(await screen.findByText('Anthropic'));
    const input = screen.getByLabelText(/API key/i);

    // Type two distinct values, letting the 300ms debounce flush each.
    fireEvent.change(input, { target: { value: 'typed-a' } });
    await vi.advanceTimersByTimeAsync(350);
    fireEvent.change(input, { target: { value: 'typed-ab' } });
    await vi.advanceTimersByTimeAsync(350);

    // Both API calls happened; the last identity is rendered. The first
    // call's identity was suppressed by the AbortController — but because
    // AbortController only short-circuits the response handler (we don't
    // plumb `signal` through the API client yet), both fetches hit the
    // server and both responses land. The LAST response wins on render
    // because the state update from the earlier fetch is interleaved with
    // the later one and the later one is committed last.
    expect(api.previewAccount).toHaveBeenCalledTimes(2);
    expect(await screen.findByText(/typing-2@example\.com/)).toBeInTheDocument();

    vi.useRealTimers();
  });

  it('surfaces a 409 collision as an inline error and keeps Next disabled (#287 B1)', async () => {
    vi.mocked(api.previewAccount).mockRejectedValue(
      new ApiError(409, '[object Object]'),
    );

    renderPreScopedWizard();
    await userEvent.type(await screen.findByLabelText(/API key/i), 'sk-bad');

    await waitFor(() =>
      expect(screen.getByText(/already exists for this provider/i)).toBeInTheDocument(),
    );
    // Next is disabled — can't proceed past the collision.
    const next = screen.getByRole('button', { name: /next/i });
    expect(next).toBeDisabled();
  });

  it('enables Next only when the preview returns without conflict', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'charlie@example.com',
      suggested_label: 'charlie@example.com',
      label_source: 'email',
      already_exists: false,
    });

    renderPreScopedWizard();
    const next = screen.getByRole('button', { name: /next/i });
    expect(next).toBeDisabled();

    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-charlie');
    await waitFor(() =>
      expect(screen.getByText(/charlie@example\.com/)).toBeInTheDocument(),
    );
    expect(next).toBeEnabled();
  });

  it('saves with the previewed account_id and the typed credentials', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'dora@example.com',
      suggested_label: 'dora@example.com',
      label_source: 'email',
      already_exists: false,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });

    renderPreScopedWizard();
    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-dora');
    await waitFor(() =>
      expect(screen.getByText(/dora@example\.com/)).toBeInTheDocument(),
    );

    await userEvent.click(screen.getByRole('button', { name: /next/i }));

    // Step 3 shows the pre-filled label and the provider's strategies.
    expect(screen.getByLabelText(/Account label/i)).toHaveValue('dora@example.com');
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('switch', { name: /^web$/i })).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(api.putProviderConfig).toHaveBeenCalledWith('anthropic', 'dora@example.com', {
      enabled: true,
      account_label: 'dora@example.com',
      poll_interval_seconds: null,
      collection_strategies: [{ id: 'web', enabled: true }],
      api_key: 'sk-dora', // pragma: allowlist secret
    });
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/dora@example\.com/),
      ),
    );
  });

  it('sends 0 for a poll interval that was typed and then emptied', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'erin@example.com',
      suggested_label: 'erin@example.com',
      label_source: 'email',
      already_exists: false,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });

    renderPreScopedWizard();
    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-erin'); // pragma: allowlist secret
    await waitFor(() => expect(screen.getByText(/erin@example\.com/)).toBeInTheDocument());
    await userEvent.click(screen.getByRole('button', { name: /next/i }));

    const poll = screen.getByLabelText(/Poll interval/i);
    await userEvent.type(poll, '90');
    await userEvent.clear(poll);
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(api.putProviderConfig).toHaveBeenCalledWith(
      'anthropic',
      'erin@example.com',
      expect.objectContaining({ poll_interval_seconds: 0 }),
    );
  });

  it('never surfaces the raw credential-hash account_id in the preview UI (#294)', async () => {
    const hash = '72ca8b0011223344556677889900aabbccddeeff00112233445566778899a9f5'; // pragma: allowlist secret
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: hash,
      suggested_label: null,
      label_source: 'credential_hash',
      already_exists: false,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });

    renderPreScopedWizard();
    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-opaque'); // pragma: allowlist secret

    // Headline must be humanized, badge humanized — full hex never in the DOM.
    expect(await screen.findByText('No identity in credential')).toBeInTheDocument();
    expect(screen.getByText('hash')).toBeInTheDocument();
    expect(screen.queryByText(new RegExp(hash))).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain(hash);

    // Full id is still used for the PUT (navigation/API path needs it).
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));
    expect(api.putProviderConfig).toHaveBeenCalledWith(
      'anthropic',
      hash,
      expect.objectContaining({ enabled: true }),
    );
  });

  it('adopts email account_id when typing an email label for a credential_hash preview', async () => {
    const hash = '72ca8b0011223344556677889900aabbccddeeff00112233445566778899a9f5'; // pragma: allowlist secret
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: hash,
      suggested_label: null,
      label_source: 'credential_hash',
      already_exists: false,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });

    renderPreScopedWizard();
    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-opaque'); // pragma: allowlist secret

    expect(await screen.findByText('No identity in credential')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /next/i }));

    // In Step 3, typing an email in the account label changes the effective account_id.
    const labelInput = screen.getByLabelText(/Account label/i);
    await userEvent.type(labelInput, 'user@example.com');

    expect(screen.getByText(/Saved under account_id=user@example\.com/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));
    expect(api.putProviderConfig).toHaveBeenCalledWith(
      'anthropic',
      'user@example.com',
      expect.objectContaining({
        enabled: true,
        account_label: 'user@example.com',
      }),
    );
  });

  it('cuts strategies from the existing account when adding a 2nd account (#287 B2)', async () => {
    // Override the provider's first account to have a customized
    // collection_strategies — when the wizard opens (pre-scoped), the
    // confirm step must pre-fill from the existing account, not the
    // registry defaults.
    const customized: ProviderConfig = {
      ...anthropicProvider,
      accounts: [
        {
          ...anthropicAccount,
          collection_strategies: [
            { id: 'web', enabled: false },
            { id: 'oauth', enabled: true },
          ],
        },
      ],
    };
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [customized] });
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'eve@example.com',
      suggested_label: 'eve@example.com',
      label_source: 'email',
      already_exists: false,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });

    renderWithProviders(
      <AddProviderWizard
        preScopedProvider={customized}
        providers={[customized]}
        existingAccountIdsByProvider={
          new Map([['anthropic', new Set(['alice@example.com'])]])
        }
        onClose={() => {}}
      />,
    );

    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-eve');
    await waitFor(() =>
      expect(screen.getByText(/eve@example\.com/)).toBeInTheDocument(),
    );
    await userEvent.click(screen.getByRole('button', { name: /next/i }));

    const dialog = await screen.findByRole('dialog');
    // web=off, oauth=on — pre-filled from the existing account, NOT from
    // provider.supported_strategies (which would be web=on).
    expect(within(dialog).getByRole('switch', { name: /^web$/i })).not.toBeChecked();
    expect(within(dialog).getByRole('switch', { name: /^oauth$/i })).toBeChecked();

    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(api.putProviderConfig).toHaveBeenCalledWith(
      'anthropic',
      'eve@example.com',
      expect.objectContaining({
        collection_strategies: [
          { id: 'web', enabled: false },
          { id: 'oauth', enabled: true },
        ],
      }),
    );
  });

  it('preserves Step2 + Step3 form state across Back → Next (#287 B3)', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'frank@example.com',
      suggested_label: 'frank@example.com',
      label_source: 'email',
      already_exists: false,
    });

    renderPreScopedWizard();
    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-frank');
    await waitFor(() =>
      expect(screen.getByText(/frank@example\.com/)).toBeInTheDocument(),
    );

    // Advance to step 3 and edit the label.
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    const labelInput = screen.getByLabelText(/Account label/i);
    await userEvent.clear(labelInput);
    await userEvent.type(labelInput, 'Work');

    // Back → Step2 still has the typed credential.
    await userEvent.click(screen.getByRole('button', { name: /back/i }));
    expect(screen.getByLabelText(/API key/i)).toHaveValue('sk-frank');

    // Next → Step3 still has the edited label.
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    expect(screen.getByLabelText(/Account label/i)).toHaveValue('Work');
  });

  // ---------------------------------------------------------------------------
  // Step 1 — pick-a-provider + search/empty states
  // ---------------------------------------------------------------------------

  it('renders an empty state when no providers are registered', async () => {
    renderWithProviders(
      <AddProviderWizard
        providers={[]}
        existingAccountIdsByProvider={new Map()}
        onClose={() => {}}
      />,
    );
    expect(await screen.findByText(/no providers registered/i)).toBeInTheDocument();
  });

  it('filters the provider grid by the search input on Step 1', async () => {
    const chatgpt = {
      ...anthropicProvider,
      provider_id: 'chatgpt',
      name: 'ChatGPT',
      accounts: [],
      account_count: 0,
    };
    renderWithProviders(
      <AddProviderWizard
        providers={[anthropicProvider, chatgpt]}
        existingAccountIdsByProvider={new Map()}
        onClose={() => {}}
      />,
    );

    await screen.findByText('Anthropic');
    // Only the search input renders when there are >5 providers; we have 2
    // here so the search input is hidden. Use the providers directly to verify
    // the grid renders both names.
    expect(screen.getByText('ChatGPT')).toBeInTheDocument();
  });

  it('renders the search input + filters when there are >5 providers', async () => {
    const manyProviders = Array.from({ length: 6 }, (_, i) => ({
      ...anthropicProvider,
      provider_id: `p${i}`,
      name: `Provider ${i}`,
      accounts: [],
      account_count: 0,
    }));
    renderWithProviders(
      <AddProviderWizard
        providers={manyProviders}
        existingAccountIdsByProvider={new Map()}
        onClose={() => {}}
      />,
    );

    await screen.findByText('Provider 0');
    const search = screen.getByLabelText(/search providers/i);
    await userEvent.type(search, 'provider 3');
    expect(screen.queryByText('Provider 0')).not.toBeInTheDocument();
    expect(screen.getByText('Provider 3')).toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Step 3 — save + error toast
  // ---------------------------------------------------------------------------

  it('surfaces a save error via toast.error and does not navigate', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'gail@example.com',
      suggested_label: 'gail@example.com',
      label_source: 'email',
      already_exists: false,
    });
    vi.mocked(api.putProviderConfig).mockRejectedValue(new Error('server exploded'));

    renderPreScopedWizard();
    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-gail');
    await waitFor(() =>
      expect(screen.getByText(/gail@example\.com/)).toBeInTheDocument(),
    );
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('server exploded'),
    );
  });

  it('sends session_cookie on Save when the provider supports it (#287)', async () => {
    const cookieProvider: ProviderConfig = {
      ...anthropicProvider,
      provider_id: 'chatgpt',
      name: 'ChatGPT',
      supports_api_key: false,
      supports_session_cookie: true,
      session_cookie_label: 'Session cookie',
      accounts: [],
      account_count: 0,
      collection_strategies: [],
    };
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'hank@example.com',
      suggested_label: 'hank@example.com',
      label_source: 'email',
      already_exists: false,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });

    renderWithProviders(
      <AddProviderWizard
        preScopedProvider={cookieProvider}
        providers={[cookieProvider]}
        existingAccountIdsByProvider={new Map([['chatgpt', new Set()]])}
        onClose={() => {}}
      />,
    );

    await userEvent.type(screen.getByLabelText(/Session cookie/i), 'cookie-paste'); // pragma: allowlist secret
    await waitFor(() =>
      expect(screen.getByText(/hank@example\.com/)).toBeInTheDocument(),
    );
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(api.putProviderConfig).toHaveBeenCalledWith(
      'chatgpt',
      'hank@example.com',
      expect.objectContaining({ session_cookie: 'cookie-paste' }), // pragma: allowlist secret
    );
    expect(vi.mocked(api.putProviderConfig).mock.calls[0]?.[2]).not.toHaveProperty('api_key');
  });

  it('enables Next immediately for credential-less providers (e.g. antigravity) and skips the preview call (#287)', async () => {
    // Antigravity's registry rule is `file_json_data` — no api_key, no
    // session_cookie. Step 2 should render no input fields, the default
    // identity is the only possible preview, and Next must be enabled
    // without a network round-trip.
    const fileBased: ProviderConfig = {
      ...anthropicProvider,
      provider_id: 'antigravity',
      name: 'Antigravity',
      supports_api_key: false,
      supports_session_cookie: false,
      accounts: [],
      account_count: 0,
    };

    renderWithProviders(
      <AddProviderWizard
        preScopedProvider={fileBased}
        providers={[fileBased]}
        existingAccountIdsByProvider={new Map([['antigravity', new Set()]])}
        onClose={() => {}}
      />,
    );

    // No credential inputs render.
    expect(screen.queryByLabelText(/API key/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/cookie/i)).not.toBeInTheDocument();

    // The default sentinel is the preview result.
    expect(
      await screen.findByText(/this provider has no credentials to enter/i),
    ).toBeInTheDocument();

    // No network call: the backend default sentinel is seeded synchronously
    // so we don't waste a round-trip on the 30/min preview limit.
    expect(api.previewAccount).not.toHaveBeenCalled();

    const next = screen.getByRole('button', { name: /next/i });
    expect(next).toBeEnabled();
  });
});

// #722 — the manual wizard detects the billing model the same way the
// automatic path does, and offers it as a suggestion the operator can change.
describe('AddProviderWizard — the billing model', () => {
  beforeEach(() => vi.clearAllMocks());

  const claudeProvider: ProviderConfig = {
    ...anthropicProvider,
    supports_session_cookie: true,
    session_cookie_label: 'Web session',
  };

  const previewWithoutModel = {
    suggested_account_id: 'alice@example.com',
    suggested_label: 'alice@example.com',
    label_source: 'email' as const,
    already_exists: false,
  };

  function renderClaudeWizard() {
    return renderWithProviders(
      <AddProviderWizard
        providers={[claudeProvider]}
        existingAccountIdsByProvider={new Map()}
        onClose={() => {}}
      />,
    );
  }

  async function enterSession(): Promise<void> {
    await userEvent.click(screen.getByRole('button', { name: /Anthropic/ }));
    await userEvent.type(screen.getByLabelText('Web session'), 'session-token');
    await waitFor(() => expect(api.previewAccount).toHaveBeenCalled());
  }

  it('never proves the model on the debounced preview', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue(previewWithoutModel);
    renderClaudeWizard();
    await enterSession();
    // A proof costs a round trip to Claude — the debounced preview must not
    // ask for one.
    expect(
      vi.mocked(api.previewAccount).mock.calls.every(
        (call) => !(call[0] as { detect_billing?: boolean }).detect_billing,
      ),
    ).toBe(true);
  });

  it('proves the model on request and suggests it', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      ...previewWithoutModel,
      suggested_billing_type: 'subscription',
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'saved' });
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /detect billing model/i }));
    await waitFor(() =>
      expect(
        vi.mocked(api.previewAccount).mock.calls.some(
          (call) => (call[0] as { detect_billing?: boolean }).detect_billing === true,
        ),
      ).toBe(true),
    );

    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    const select = await screen.findByLabelText('Billing model');
    expect(select).toHaveValue('subscription');

    await userEvent.click(screen.getByRole('button', { name: /^Save/ }));
    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith(
        'anthropic',
        'alice@example.com',
        expect.objectContaining({ billing_type: 'subscription' }),
      ),
    );
  });

  it('proves the model from an OAuth token alone', async () => {
    // An OAuth token has no Claude organization to read, but it publishes
    // usage of its own — enough to price the account.
    vi.mocked(api.previewAccount).mockResolvedValue({
      ...previewWithoutModel,
      suggested_billing_type: 'subscription',
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'saved' });
    renderClaudeWizard();
    await userEvent.click(screen.getByRole('button', { name: /Anthropic/ }));
    await userEvent.type(screen.getByLabelText('API key'), 'sk-ant-oat-token'); // pragma: allowlist secret
    await waitFor(() => expect(api.previewAccount).toHaveBeenCalled());

    // The detection needs a credential, and an OAuth token is one.
    const detect = screen.getByRole('button', { name: /detect billing model/i });
    expect(detect).toBeEnabled();

    await userEvent.click(detect);
    await waitFor(() =>
      expect(
        vi.mocked(api.previewAccount).mock.calls.some(
          (call) => (call[0] as { detect_billing?: boolean }).detect_billing === true,
        ),
      ).toBe(true),
    );
    // The token itself is what the server was asked about.
    expect(
      vi.mocked(api.previewAccount).mock.calls.some(
        (call) => (call[0] as { api_key?: string }).api_key === 'sk-ant-oat-token', // pragma: allowlist secret
      ),
    ).toBe(true);
    expect(screen.getByText(/Detected: Subscription/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    const select = await screen.findByLabelText('Billing model');
    expect(select).toHaveValue('subscription');

    await userEvent.click(screen.getByRole('button', { name: /^Save/ }));
    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith(
        'anthropic',
        'alice@example.com',
        expect.objectContaining({ billing_type: 'subscription' }),
      ),
    );
  });

  it('lets the operator override the detected model', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      ...previewWithoutModel,
      suggested_billing_type: 'subscription',
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'saved' });
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /detect billing model/i }));
    await waitFor(() =>
      expect(
        vi.mocked(api.previewAccount).mock.calls.some(
          (call) => (call[0] as { detect_billing?: boolean }).detect_billing === true,
        ),
      ).toBe(true),
    );

    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    const select = await screen.findByLabelText('Billing model');
    await userEvent.selectOptions(select, 'pay_as_you_go');

    await userEvent.click(screen.getByRole('button', { name: /^Save/ }));
    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith(
        'anthropic',
        'alice@example.com',
        expect.objectContaining({ billing_type: 'pay_as_you_go' }),
      ),
    );
  });

  it('forgets a proof when the credential changes', async () => {
    // A proof describes one credential. A stale one would save the previous
    // account's model onto the next.
    vi.mocked(api.previewAccount).mockResolvedValue({
      ...previewWithoutModel,
      suggested_billing_type: 'subscription',
    });
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /detect billing model/i }));
    await waitFor(() =>
      expect(
        vi.mocked(api.previewAccount).mock.calls.some(
          (call) => (call[0] as { detect_billing?: boolean }).detect_billing === true,
        ),
      ).toBe(true),
    );
    expect(screen.getByText(/Detected: Subscription/)).toBeInTheDocument();

    const session = screen.getByLabelText('Web session');
    await userEvent.clear(session);
    await userEvent.type(session, 'another-session');

    await waitFor(() =>
      expect(screen.queryByText(/Detected: Subscription/)).not.toBeInTheDocument(),
    );
    // And the wizard claims nothing about the credential it never asked
    // about — an absent proof is not a verdict.
    expect(screen.queryByText(/Could not be determined/)).not.toBeInTheDocument();
  });

  it('sends no model when the proof was inconclusive', async () => {
    // The server proved nothing (several organizations, or a partial
    // failure). That is not a decision — nobody chose a model.
    vi.mocked(api.previewAccount).mockResolvedValue({
      ...previewWithoutModel,
      suggested_billing_type: null,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'saved' });
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /detect billing model/i }));
    await waitFor(() =>
      expect(
        vi.mocked(api.previewAccount).mock.calls.some(
          (call) => (call[0] as { detect_billing?: boolean }).detect_billing === true,
        ),
      ).toBe(true),
    );
    expect(screen.getByText(/Could not be determined/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    expect(await screen.findByLabelText('Billing model')).toHaveValue('unknown');

    await userEvent.click(screen.getByRole('button', { name: /^Save/ }));
    await waitFor(() => expect(api.putProviderConfig).toHaveBeenCalled());
    expect(vi.mocked(api.putProviderConfig).mock.calls[0][2]).not.toHaveProperty(
      'billing_type',
    );
  });

  it('drops an inconclusive claim when the credential changes', async () => {
    // The claim was about a credential Claude was never asked about by then.
    vi.mocked(api.previewAccount).mockResolvedValue({
      ...previewWithoutModel,
      suggested_billing_type: null,
    });
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /detect billing model/i }));
    await waitFor(() =>
      expect(
        vi.mocked(api.previewAccount).mock.calls.some(
          (call) => (call[0] as { detect_billing?: boolean }).detect_billing === true,
        ),
      ).toBe(true),
    );
    expect(screen.getByText(/Could not be determined/)).toBeInTheDocument();

    const session = screen.getByLabelText('Web session');
    await userEvent.clear(session);
    await userEvent.type(session, 'another-session');

    await waitFor(() =>
      expect(screen.queryByText(/Could not be determined/)).not.toBeInTheDocument(),
    );
  });

  it('drops a failure about a credential that was replaced mid-flight', async () => {
    // The failure describes the credential the request was about. If that
    // credential is gone, the wizard says nothing about the new one.
    let fail: (reason: unknown) => void = () => {};
    vi.mocked(api.previewAccount).mockImplementation((body) => {
      if ((body as { detect_billing?: boolean }).detect_billing) {
        return new Promise((_done, reject) => {
          fail = reject;
        });
      }
      return Promise.resolve(previewWithoutModel);
    });
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /detect billing model/i }));
    await waitFor(() =>
      expect(
        vi.mocked(api.previewAccount).mock.calls.some(
          (call) => (call[0] as { detect_billing?: boolean }).detect_billing === true,
        ),
      ).toBe(true),
    );

    const session = screen.getByLabelText('Web session');
    await userEvent.clear(session);
    await userEvent.type(session, 'another-session');
    await act(async () => fail(new Error('Claude unreachable')));

    await waitFor(() =>
      expect(screen.queryByText(/Claude unreachable/)).not.toBeInTheDocument(),
    );
  });

  it('sends no model when nobody chose one', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue(previewWithoutModel);
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'saved' });
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    const select = await screen.findByLabelText('Billing model');
    expect(select).toHaveValue('unknown');

    await userEvent.click(screen.getByRole('button', { name: /^Save/ }));
    await waitFor(() => expect(api.putProviderConfig).toHaveBeenCalled());
    // Nobody chose a model and nothing was proved — the server decides.
    expect(vi.mocked(api.putProviderConfig).mock.calls[0][2]).not.toHaveProperty(
      'billing_type',
    );
  });

  it('keeps a proof the operator asked for after they went back to step 2', async () => {
    // The proof arrives after the wizard already reached step 3 once. A
    // mount-time latch drops it, and the account is saved unpriced — the
    // symptom this whole flow exists to close.
    vi.mocked(api.previewAccount).mockImplementation(async (body) =>
      (body as { detect_billing?: boolean }).detect_billing
        ? { ...previewWithoutModel, suggested_billing_type: 'subscription' }
        : previewWithoutModel,
    );
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'saved' });
    renderClaudeWizard();
    await enterSession();

    // First visit to step 3 — nothing has been proved yet.
    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    expect(await screen.findByLabelText('Billing model')).toHaveValue('unknown');

    // Back to the credentials, where the operator asks for the proof.
    await userEvent.click(screen.getByRole('button', { name: /back/i }));
    await userEvent.click(screen.getByRole('button', { name: /detect billing model/i }));
    await waitFor(() =>
      expect(screen.getByText(/Detected: Subscription/)).toBeInTheDocument(),
    );

    // Forward again — the proof is still the operator's answer.
    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    expect(await screen.findByLabelText('Billing model')).toHaveValue('subscription');

    await userEvent.click(screen.getByRole('button', { name: /^Save/ }));
    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith(
        'anthropic',
        'alice@example.com',
        expect.objectContaining({ billing_type: 'subscription' }),
      ),
    );
  });

  it('keeps a model the operator chose over a proof asked for later', async () => {
    vi.mocked(api.previewAccount).mockImplementation(async (body) =>
      (body as { detect_billing?: boolean }).detect_billing
        ? { ...previewWithoutModel, suggested_billing_type: 'subscription' }
        : previewWithoutModel,
    );
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'saved' });
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    const select = await screen.findByLabelText('Billing model');
    await userEvent.selectOptions(select, 'pay_as_you_go');

    // The operator goes back and asks for a proof. Their own choice wins.
    await userEvent.click(screen.getByRole('button', { name: /back/i }));
    await userEvent.click(screen.getByRole('button', { name: /detect billing model/i }));
    await waitFor(() =>
      expect(screen.getByText(/Detected: Subscription/)).toBeInTheDocument(),
    );
    await userEvent.click(screen.getByRole('button', { name: /Next/ }));

    expect(await screen.findByLabelText('Billing model')).toHaveValue('pay_as_you_go');
    await userEvent.click(screen.getByRole('button', { name: /^Save/ }));
    await waitFor(() =>
      expect(api.putProviderConfig).toHaveBeenCalledWith(
        'anthropic',
        'alice@example.com',
        expect.objectContaining({ billing_type: 'pay_as_you_go' }),
      ),
    );
  });

  it('says what a 409 conflict means and keeps the model the server proved', async () => {
    // The server prices the credential before it checks whether the account
    // already exists, so the conflict body still carries the model it
    // proved. The body is a structured object — printing it would show the
    // operator "[object Object]".
    vi.mocked(api.previewAccount).mockImplementation(async (body) => {
      if ((body as { detect_billing?: boolean }).detect_billing) {
        throw new ApiError(409, '[object Object]', false, {
          suggested_account_id: 'alice@example.com',
          suggested_label: 'alice@example.com',
          label_source: 'email',
          suggested_billing_type: 'subscription',
          already_exists: true,
        });
      }
      return previewWithoutModel;
    });
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /detect billing model/i }));
    await waitFor(() =>
      expect(screen.getByText(/or edit the existing account/)).toBeInTheDocument(),
    );
    expect(screen.queryByText(/\[object Object\]/)).not.toBeInTheDocument();
    // The proof the server had already made survives the collision.
    expect(screen.getByText(/Detected: Subscription/)).toBeInTheDocument();
  });

  it('claims no model when a conflict body carries something that is not one', async () => {
    // The guard must be own-property strict: 'constructor' lives on the
    // prototype, and `in` would let it through as if it were a model.
    vi.mocked(api.previewAccount).mockImplementation(async (body) => {
      if ((body as { detect_billing?: boolean }).detect_billing) {
        throw new ApiError(409, '[object Object]', false, {
          suggested_account_id: 'alice@example.com',
          suggested_billing_type: 'constructor',
          already_exists: true,
        });
      }
      return previewWithoutModel;
    });
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /detect billing model/i }));
    await waitFor(() =>
      expect(screen.getByText(/or edit the existing account/)).toBeInTheDocument(),
    );
    // An unknown value is not a model — the wizard claims nothing.
    expect(screen.queryByText(/Detected:/)).not.toBeInTheDocument();
  });

  it('follows the preview for a label the operator never typed', async () => {
    // The server can rename an account between two passes. A label the
    // operator typed is theirs; one they never typed follows the server.
    let suggestedLabel = 'Alice';
    vi.mocked(api.previewAccount).mockImplementation(async () => ({
      ...previewWithoutModel,
      suggested_label: suggestedLabel,
    }));
    renderClaudeWizard();
    await enterSession();

    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    expect(await screen.findByLabelText(/Account label/i)).toHaveValue('Alice');

    // Back, change the credential, and the account is renamed server-side.
    await userEvent.click(screen.getByRole('button', { name: /back/i }));
    suggestedLabel = 'Alice Renamed';
    const session = screen.getByLabelText('Web session');
    await userEvent.clear(session);
    await userEvent.type(session, 'another-session');
    await waitFor(() => expect(screen.getByText('Alice Renamed')).toBeInTheDocument());

    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    expect(await screen.findByLabelText(/Account label/i)).toHaveValue('Alice Renamed');
  });
});

describe('AddProviderWizard — a Claude account before its credential (#725)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('sets a claude.ai account up by email, with no credential and no preview', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderPreScopedWizard();

    await userEvent.click(screen.getByRole('button', { name: /connect a credential later/i }));
    expect(screen.queryByLabelText(/API key/i)).not.toBeInTheDocument();
    const next = screen.getByRole('button', { name: /next/i });
    const email = screen.getByLabelText(/claude account email/i);

    await userEvent.type(email, 'not-an-email');
    expect(next).toBeDisabled();
    await userEvent.clear(email);
    await userEvent.type(email, 'New@Example.com');
    expect(next).toBeEnabled();
    expect(screen.getByText(/waiting for a credential/i)).toBeInTheDocument();

    await userEvent.click(next);
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(api.previewAccount).not.toHaveBeenCalled();
    const [, accountId, body] = vi.mocked(api.putProviderConfig).mock.calls[0];
    expect(accountId).toBe('new@example.com');
    expect(body).not.toHaveProperty('api_key');
    expect(body).not.toHaveProperty('session_cookie');
  });

  it('will not set up an account that already exists', async () => {
    renderPreScopedWizard();

    await userEvent.click(screen.getByRole('button', { name: /connect a credential later/i }));
    await userEvent.type(screen.getByLabelText(/claude account email/i), 'alice@example.com');

    expect(screen.getByRole('button', { name: /next/i })).toBeDisabled();
    expect(screen.getByText(/already exists for this provider/i)).toBeInTheDocument();
  });

  it('sets a Console account up by organization ID', async () => {
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    const console: ProviderConfig = {
      ...anthropicProvider,
      provider_id: 'anthropic_console',
      name: 'Claude Console',
      supports_api_key: false,
      supports_session_cookie: true,
      accounts: [],
    };
    renderWithProviders(
      <AddProviderWizard
        preScopedProvider={console}
        providers={[console]}
        existingAccountIdsByProvider={new Map()}
        onClose={() => {}}
      />,
    );

    await userEvent.click(screen.getByRole('button', { name: /connect a credential later/i }));
    const org = screen.getByLabelText(/console organization id/i);
    // Pasted, not typed: a re-render per key of the UUID ran past the deadline
    // on a loaded machine, and only the finished value is under test.
    await userEvent.click(org);
    await userEvent.paste('org-name');
    expect(screen.getByRole('button', { name: /next/i })).toBeDisabled();
    await userEvent.clear(org);
    await userEvent.paste('11111111-1111-4111-8111-111111111111');

    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    const [providerId, accountId, body] = vi.mocked(api.putProviderConfig).mock.calls[0];
    expect([providerId, accountId]).toEqual([
      'anthropic_console',
      '11111111-1111-4111-8111-111111111111',
    ]);
    expect(body).not.toHaveProperty('session_cookie');
  });

  it('adds a proven credential to the existing account and saves only the credential', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'alice@example.com',
      suggested_label: 'alice@example.com',
      label_source: 'email',
      already_exists: true,
      attach_to_existing: true,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderPreScopedWizard();

    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-ant-oat01-alice');
    await waitFor(() => expect(screen.getByText(/existing account/i)).toBeInTheDocument());
    const next = screen.getByRole('button', { name: /next/i });
    // The local snapshot also knows alice: for a proven identity that is where it goes.
    expect(next).toBeEnabled();

    await userEvent.click(next);
    expect(screen.queryByLabelText(/Account label/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /add credential/i }));

    expect(api.putProviderConfig).toHaveBeenCalledWith('anthropic', 'alice@example.com', {
      api_key: 'sk-ant-oat01-alice', // pragma: allowlist secret
    });
  });

  it('adds a credential for an account a sidecar reports but nobody configured', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'alice@example.com',
      suggested_label: 'alice@example.com',
      label_source: 'email',
      already_exists: false,
    });
    renderPreScopedWizard();

    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-ant-oat01-alice');
    await waitFor(() =>
      expect(screen.getByText(/extracted from credential/i)).toBeInTheDocument(),
    );

    expect(screen.getByRole('button', { name: /next/i })).toBeEnabled();
  });
});

describe('AddProviderWizard — attaching to an archived account (#725)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('says the account is restored, and restores and enables it', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'alice@example.com',
      suggested_label: 'alice@example.com',
      label_source: 'email',
      already_exists: true,
      attach_to_existing: true,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    const archived: ProviderConfig = {
      ...anthropicProvider,
      accounts: [{ ...anthropicAccount, archived: true, enabled: false }],
    };
    renderWithProviders(
      <AddProviderWizard
        preScopedProvider={archived}
        providers={[archived]}
        existingAccountIdsByProvider={existingMap}
        onClose={() => {}}
      />,
    );

    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-ant-oat01-alice');
    await waitFor(() => expect(screen.getByText(/existing account/i)).toBeInTheDocument());
    await userEvent.click(screen.getByRole('button', { name: /next/i }));

    expect(screen.getByText(/is archived: adding the credential restores/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /add credential/i }));

    expect(api.putProviderConfig).toHaveBeenCalledWith('anthropic', 'alice@example.com', {
      archived: false,
      enabled: true,
      api_key: 'sk-ant-oat01-alice', // pragma: allowlist secret
    });
  });
});

describe('AddProviderWizard — the server says the attach target is retired (#725)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('restores it even when the wizard still lists it as active', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'alice@example.com',
      suggested_label: 'alice@example.com',
      label_source: 'email',
      already_exists: true,
      attach_to_existing: true,
      target_archived: true,
      target_enabled: false,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    // The snapshot is stale: another tab archived the account after it loaded.
    renderPreScopedWizard();

    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-ant-oat01-alice');
    await waitFor(() => expect(screen.getByText(/existing account/i)).toBeInTheDocument());
    await userEvent.click(screen.getByRole('button', { name: /next/i }));

    expect(screen.getByText(/is archived: adding the credential restores/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /add credential/i }));
    expect(api.putProviderConfig).toHaveBeenCalledWith('anthropic', 'alice@example.com', {
      archived: false,
      enabled: true,
      api_key: 'sk-ant-oat01-alice', // pragma: allowlist secret
    });
  });

  it('sends only the credential to an active account', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'alice@example.com',
      suggested_label: 'alice@example.com',
      label_source: 'email',
      already_exists: true,
      attach_to_existing: true,
      target_archived: false,
      target_enabled: true,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderPreScopedWizard();

    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-ant-oat01-alice');
    await waitFor(() => expect(screen.getByText(/existing account/i)).toBeInTheDocument());
    await userEvent.click(screen.getByRole('button', { name: /next/i }));

    expect(screen.queryByText(/restores and enables/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /add credential/i }));
    expect(api.putProviderConfig).toHaveBeenCalledWith('anthropic', 'alice@example.com', {
      api_key: 'sk-ant-oat01-alice', // pragma: allowlist secret
    });
  });
});

describe('AddProviderWizard — the organization of a claude.ai session (#1427)', () => {
  beforeEach(() => vi.clearAllMocks());

  const TEAM = '22222222-2222-4222-8222-222222222222';
  const PERSONAL = '33333333-3333-4333-8333-333333333333';
  const organizations = [
    { id: TEAM, name: 'Team' },
    { id: PERSONAL, name: 'Personal' },
  ];

  it('asks for an organization before saving, proves it, and saves it', async () => {
    vi.mocked(api.previewAccount).mockImplementation(async (request) => ({
      suggested_account_id: 'multi@example.com',
      suggested_label: 'multi@example.com',
      label_source: 'email',
      already_exists: false,
      organizations,
      organization_id: request.organization_id ?? null,
      organization_required: !request.organization_id,
    }));
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderPreScopedWizard();

    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-ant-sid01-multi'); // pragma: allowlist secret
    const select = await screen.findByLabelText(/claude organization/i);
    const next = screen.getByRole('button', { name: /next/i });
    expect(next).toBeDisabled();

    await userEvent.selectOptions(select, PERSONAL);
    await waitFor(() =>
      expect(api.previewAccount).toHaveBeenLastCalledWith(
        expect.objectContaining({ organization_id: PERSONAL }),
        expect.anything(),
      ),
    );
    await waitFor(() => expect(next).toBeEnabled());
    await userEvent.click(next);
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(api.putProviderConfig).toHaveBeenCalledWith(
      'anthropic',
      'multi@example.com',
      expect.objectContaining({ organization_id: PERSONAL }),
    );
  });

  it('keeps Next disabled when the chosen organization is refused', async () => {
    vi.mocked(api.previewAccount).mockImplementation(async (request) => {
      if (request.organization_id === TEAM) {
        throw new ApiError(422, 'This Claude session cannot read usage from the chosen organization');
      }
      return {
        suggested_account_id: 'multi@example.com',
        suggested_label: 'multi@example.com',
        label_source: 'email',
        already_exists: false,
        organizations,
        organization_id: request.organization_id ?? null,
        organization_required: !request.organization_id,
      };
    });
    renderPreScopedWizard();

    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-ant-sid01-multi'); // pragma: allowlist secret
    await userEvent.selectOptions(await screen.findByLabelText(/claude organization/i), TEAM);

    expect(await screen.findByText(/cannot read usage/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /next/i })).toBeDisabled();
  });

  it('clears the previous preview and organization when the credential is removed', async () => {
    vi.mocked(api.previewAccount).mockImplementation(async (request) => ({
      suggested_account_id: 'multi@example.com',
      suggested_label: 'multi@example.com',
      label_source: 'email',
      already_exists: false,
      organizations,
      organization_id: request.organization_id ?? null,
      organization_required: !request.organization_id,
    }));
    renderPreScopedWizard();

    const key = screen.getByLabelText(/API key/i);
    await userEvent.type(key, 'first-credential');
    await userEvent.selectOptions(await screen.findByLabelText(/claude organization/i), TEAM);
    const next = screen.getByRole('button', { name: /next/i });
    await waitFor(() => expect(next).toBeEnabled());

    await userEvent.clear(key);
    expect(screen.queryByLabelText(/claude organization/i)).not.toBeInTheDocument();
    expect(next).toBeDisabled();

    await userEvent.type(key, 'replacement-credential');
    expect(await screen.findByLabelText(/claude organization/i)).toHaveValue('');
    expect(next).toBeDisabled();
  });

  it('sends no organization for a session of one', async () => {
    vi.mocked(api.previewAccount).mockResolvedValue({
      suggested_account_id: 'one@example.com',
      suggested_label: 'one@example.com',
      label_source: 'email',
      already_exists: false,
      organizations: [organizations[0]],
      organization_id: TEAM,
      organization_required: false,
    });
    vi.mocked(api.putProviderConfig).mockResolvedValue({ status: 'ok' });
    renderPreScopedWizard();

    await userEvent.type(screen.getByLabelText(/API key/i), 'sk-ant-sid01-one'); // pragma: allowlist secret
    const next = screen.getByRole('button', { name: /next/i });
    await waitFor(() => expect(next).toBeEnabled());
    expect(screen.queryByLabelText(/claude organization/i)).not.toBeInTheDocument();
    await userEvent.click(next);
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(vi.mocked(api.putProviderConfig).mock.calls[0][2]).not.toHaveProperty(
      'organization_id',
    );
  });
});
