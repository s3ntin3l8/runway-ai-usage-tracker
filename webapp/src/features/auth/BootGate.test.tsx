// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { BootGate } from './BootGate';
import { fetchAppConfig, fetchSettings, login } from '@/api/endpoints';
import { ApiError, clearAdminKey, getAdminKey } from '@/api/client';
import { reloadPage } from '@/lib/reload';

vi.mock('@/api/endpoints', () => ({
  fetchSettings: vi.fn(),
  fetchAppConfig: vi.fn(),
  login: vi.fn(),
}));

// `window.location` cannot be replaced in every environment: jsdom inside a
// vm context makes it non-configurable, so `vi.stubGlobal('location', ...)`
// throws, and `location.reload` is not writable either. The reload goes
// through a module, which is mockable.
vi.mock('@/lib/reload', () => ({ reloadPage: vi.fn() }));

vi.mock('@/api/client', async () => {
  // Keep the real ApiError export — BootGate does `instanceof ApiError` to
  // tell an upstream SSO redirect apart from a genuine outage, and only the
  // admin-key helpers below need mocking.
  const actual = await vi.importActual<typeof import('@/api/client')>('@/api/client');
  return {
    ...actual,
    getAdminKey: vi.fn(),
    clearAdminKey: vi.fn(),
  };
});

const mockSettings = vi.mocked(fetchSettings);
const mockAppConfig = vi.mocked(fetchAppConfig);
const mockLogin = vi.mocked(login);
const mockGetAdminKey = vi.mocked(getAdminKey);
const mockReload = vi.mocked(reloadPage);
const mockClearAdminKey = vi.mocked(clearAdminKey);

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  // Default: no legacy key, so the migration effect is a no-op.
  mockGetAdminKey.mockReturnValue(null);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function renderGate(child: ReactNode = <div>dashboard-content</div>) {
  // retry:false so rejected queries surface immediately instead of backing off.
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={qc}>
      <BootGate>{child}</BootGate>
    </QueryClientProvider>,
  );
  return { ...view, qc };
}

// Boots an open instance, types into a child input, then fails a settings refetch.
async function typeThenFailRefetch(error: Error) {
  const user = userEvent.setup();
  mockSettings.mockResolvedValueOnce({ admin_auth_required: false, is_authenticated: false });
  mockAppConfig.mockResolvedValue({});
  const { qc } = renderGate(<input aria-label="draft" />);
  await user.type(await screen.findByLabelText('draft'), 'half-filled');
  mockSettings.mockRejectedValue(error);
  await act(() => qc.refetchQueries({ queryKey: ['system', 'settings'] }));
  await waitFor(() =>
    expect(qc.getQueryState(['system', 'settings'])?.status).toBe('error'),
  );
}

describe('BootGate', () => {
  it('keeps the page mounted while it refetches a failed app config', async () => {
    mockSettings.mockResolvedValue({ admin_auth_required: false, is_authenticated: true });
    mockAppConfig.mockRejectedValue(new Error('boom'));
    function Page() {
      const config = useQuery({ queryKey: ['system', 'app-config'], queryFn: fetchAppConfig });
      return <div>{config.isError ? 'page-error' : 'page-loading'}</div>;
    }
    renderGate(<Page />);

    expect(await screen.findByText('page-error')).toBeTruthy();
    // Boot plus the page's own mount: no more.
    expect(mockAppConfig).toHaveBeenCalledTimes(2);
  });

  it('shows backend-unreachable when settings fails to load', async () => {
    mockSettings.mockRejectedValue(new Error('offline'));
    mockAppConfig.mockResolvedValue({});
    renderGate();
    expect(await screen.findByText(/backend unreachable/i)).toBeTruthy();
    expect(screen.queryByText('dashboard-content')).toBeNull();
  });

  it('keeps the app and typed input when a settings refetch fails', async () => {
    await typeThenFailRefetch(new Error('offline'));

    expect(screen.getByLabelText<HTMLInputElement>('draft').value).toBe('half-filled');
    expect(screen.queryByText(/backend unreachable/i)).toBeNull();
  });

  it('shows the session-expired screen when a refetch hits an upstream SSO redirect', async () => {
    await typeThenFailRefetch(new ApiError(0, 'Authentication required', true));

    expect(await screen.findByRole('button', { name: /sign in/i })).toBeTruthy();
    expect(screen.queryByLabelText('draft')).toBeNull();
  });

  it('shows a session-expired screen when settings hits an upstream SSO redirect', async () => {
    mockSettings.mockRejectedValue(new ApiError(0, 'Authentication required', true));
    mockAppConfig.mockResolvedValue({});
    renderGate();
    expect(await screen.findByText(/session expired/i)).toBeTruthy();
    expect(screen.queryByText(/backend unreachable/i)).toBeNull();
    expect(screen.queryByText('dashboard-content')).toBeNull();
  });

  it('reloads the page when "Sign in" is clicked on the session-expired screen', async () => {
    const user = userEvent.setup();
    mockSettings.mockRejectedValue(new ApiError(0, 'Authentication required', true));
    mockAppConfig.mockResolvedValue({});
    renderGate();

    await user.click(await screen.findByRole('button', { name: /sign in/i }));
    expect(mockReload).toHaveBeenCalledTimes(1);
  });

  it('shows the admin-key screen when the instance is locked', async () => {
    mockSettings.mockResolvedValue({
      admin_auth_required: true,
      is_authenticated: false,
    });
    mockAppConfig.mockResolvedValue({});
    renderGate();
    expect(await screen.findByText(/requires an admin key/i)).toBeTruthy();
    expect(screen.queryByText('dashboard-content')).toBeNull();
  });

  it('renders children once settings resolve and the instance is open', async () => {
    mockSettings.mockResolvedValue({
      admin_auth_required: false,
      is_authenticated: false,
    });
    mockAppConfig.mockResolvedValue({ user_timezone: 'UTC' });
    renderGate();
    expect(await screen.findByText('dashboard-content')).toBeTruthy();
  });

  it('renders children when an authenticated user has admin auth on', async () => {
    mockSettings.mockResolvedValue({
      admin_auth_required: true,
      is_authenticated: true,
    });
    mockAppConfig.mockResolvedValue({});
    renderGate();
    await waitFor(() => expect(screen.getByText('dashboard-content')).toBeTruthy());
  });

  it('shows the loading mark while settings are still pending', () => {
    // Never-resolving promises keep both queries in the pending branch.
    mockSettings.mockReturnValue(new Promise(() => {}) as never);
    mockAppConfig.mockReturnValue(new Promise(() => {}) as never);
    const { container } = renderGate();
    expect(screen.queryByText('dashboard-content')).toBeNull();
    expect(screen.queryByText(/backend unreachable/i)).toBeNull();
    // The pulse mark is the only thing rendered during boot.
    expect(container.querySelector('.animate-pulse')).toBeTruthy();
  });

  it('refetches settings when the retry button is clicked', async () => {
    const user = userEvent.setup();
    mockSettings.mockRejectedValueOnce(new Error('offline'));
    mockAppConfig.mockResolvedValue({});
    renderGate();

    expect(await screen.findByText(/backend unreachable/i)).toBeTruthy();
    expect(mockSettings).toHaveBeenCalledTimes(1);

    // The retry now succeeds with an open instance, so children should appear.
    mockSettings.mockResolvedValue({
      admin_auth_required: false,
      is_authenticated: false,
    });
    await user.click(screen.getByRole('button', { name: /retry/i }));

    expect(await screen.findByText('dashboard-content')).toBeTruthy();
    expect(mockSettings.mock.calls.length).toBeGreaterThan(1);
  });

  it(
    'auto-recovers from a transient backend outage without a retry click',
    async () => {
      mockSettings.mockRejectedValueOnce(new Error('offline'));
      mockAppConfig.mockResolvedValue({});
      renderGate();

      expect(await screen.findByText(/backend unreachable/i)).toBeTruthy();
      expect(mockSettings).toHaveBeenCalledTimes(1);

      // Backend is back — the error-only refetchInterval (3s, real timers here)
      // should pick this up on its own, with no user interaction.
      mockSettings.mockResolvedValue({
        admin_auth_required: false,
        is_authenticated: false,
      });

      expect(await screen.findByText('dashboard-content', {}, { timeout: 8000 })).toBeTruthy();
    },
    10_000,
  );

  it('ignores an empty-key submit on the auth screen', async () => {
    const user = userEvent.setup();
    mockSettings.mockResolvedValue({
      admin_auth_required: true,
      is_authenticated: false,
    });
    mockAppConfig.mockResolvedValue({});
    renderGate();

    await screen.findByText(/requires an admin key/i);
    // Submitting with a blank/whitespace key must short-circuit before login().
    await user.click(screen.getByRole('button', { name: /unlock/i }));

    expect(mockLogin).not.toHaveBeenCalled();
    expect(screen.queryByText(/not accepted/i)).toBeNull();
  });

  it('unlocks the app when a valid admin key is submitted', async () => {
    const user = userEvent.setup();
    mockSettings.mockResolvedValueOnce({
      admin_auth_required: true,
      is_authenticated: false,
    });
    mockAppConfig.mockResolvedValue({});
    renderGate();

    await screen.findByText(/requires an admin key/i);

    // login() sets the cookie; the post-invalidate settings refetch now reports
    // an authenticated session.
    mockLogin.mockResolvedValue({ is_authenticated: true });
    mockSettings.mockResolvedValue({
      admin_auth_required: true,
      is_authenticated: true,
    });

    await user.type(screen.getByLabelText(/admin key/i), 'super-secret');
    await user.click(screen.getByRole('button', { name: /unlock/i }));

    expect(mockLogin).toHaveBeenCalledWith('super-secret', false);
    expect(await screen.findByText('dashboard-content')).toBeTruthy();
    expect(screen.queryByText(/not accepted/i)).toBeNull();
  });

  it('passes the remember-me choice to login', async () => {
    const user = userEvent.setup();
    mockSettings.mockResolvedValue({
      admin_auth_required: true,
      is_authenticated: false,
    });
    mockAppConfig.mockResolvedValue({});
    mockLogin.mockResolvedValue({ is_authenticated: true });
    renderGate();

    await screen.findByText(/requires an admin key/i);
    await user.type(screen.getByLabelText(/admin key/i), 'super-secret');
    await user.click(screen.getByLabelText(/remember me/i));
    await user.click(screen.getByRole('button', { name: /unlock/i }));

    expect(mockLogin).toHaveBeenCalledWith('super-secret', true);
  });

  it('shows an error when the submitted key is rejected', async () => {
    const user = userEvent.setup();
    mockSettings.mockResolvedValue({
      admin_auth_required: true,
      is_authenticated: false,
    });
    mockAppConfig.mockResolvedValue({});
    renderGate();

    await screen.findByText(/requires an admin key/i);

    // login() rejects on a bad key → stays locked with an error.
    mockLogin.mockRejectedValue(new Error('403'));

    await user.type(screen.getByLabelText(/admin key/i), 'wrong-key');
    await user.click(screen.getByRole('button', { name: /unlock/i }));

    expect(mockLogin).toHaveBeenCalledWith('wrong-key', false);
    expect(await screen.findByText(/not accepted/i)).toBeTruthy();
    expect(screen.queryByText('dashboard-content')).toBeNull();
  });

  it('migrates a legacy localStorage key to a session cookie, then clears it', async () => {
    mockGetAdminKey.mockReturnValue('legacy-key');
    mockLogin.mockResolvedValue({ is_authenticated: true });
    mockSettings.mockResolvedValue({
      admin_auth_required: true,
      is_authenticated: true,
    });
    mockAppConfig.mockResolvedValue({});
    renderGate();

    await waitFor(() => expect(mockLogin).toHaveBeenCalledWith('legacy-key', true));
    await waitFor(() => expect(mockClearAdminKey).toHaveBeenCalled());
  });

  it('keeps the legacy key if the migration exchange fails', async () => {
    mockGetAdminKey.mockReturnValue('legacy-key');
    mockLogin.mockRejectedValue(new Error('network'));
    mockSettings.mockResolvedValue({
      admin_auth_required: true,
      is_authenticated: true,
    });
    mockAppConfig.mockResolvedValue({});
    renderGate();

    await waitFor(() => expect(mockLogin).toHaveBeenCalled());
    expect(mockClearAdminKey).not.toHaveBeenCalled();
  });

  it('clears the auth-reload counter when the session-expired card is shown', async () => {
    sessionStorage.setItem('runway_auth_reload_count', '2');
    mockSettings.mockRejectedValue(new ApiError(0, 'Authentication required', true));
    mockAppConfig.mockResolvedValue({});
    renderGate();

    await screen.findByText(/session expired/i);
    expect(sessionStorage.getItem('runway_auth_reload_count')).toBeNull();
  });

  it('clears the auth-reload counter on successful boot', async () => {
    sessionStorage.setItem('runway_auth_reload_count', '1');
    mockSettings.mockResolvedValue({
      admin_auth_required: false,
      is_authenticated: false,
    });
    mockAppConfig.mockResolvedValue({ user_timezone: 'UTC' });
    renderGate();

    await screen.findByText('dashboard-content');
    expect(sessionStorage.getItem('runway_auth_reload_count')).toBeNull();
  });
});
