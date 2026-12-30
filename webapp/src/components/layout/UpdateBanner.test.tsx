import { QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { makeQueryClient, renderWithProviders } from '@/test/utils';
import { UpdateBanner } from './UpdateBanner';
import * as api from '@/api/endpoints';

vi.mock('@/api/endpoints');

const base = {
  project_name: 'Runway',
  version: '2.1.0',
};
const available = { ...base, latest_version: '2.2.0', update_available: true };
const snoozeKey = 'runway:update-snoozed-until:2.2.0';
const weekMs = 7 * 24 * 60 * 60 * 1000;

function renderAvailableUpdate(latestVersion = available.latest_version) {
  const client = makeQueryClient();
  const settings = { ...available, latest_version: latestVersion };
  client.setQueryData(['system', 'settings'], settings);
  vi.mocked(api.fetchSettings).mockResolvedValue(settings);
  return render(
    <QueryClientProvider client={client}>
      <UpdateBanner />
    </QueryClientProvider>,
  );
}

describe('UpdateBanner', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('renders nothing when up to date', async () => {
    vi.mocked(api.fetchSettings).mockResolvedValue({
      ...base,
      latest_version: '2.1.0',
      update_available: false,
    });
    const { container } = renderWithProviders(<UpdateBanner />);
    // Give the query a tick to resolve; banner must stay absent.
    await waitFor(() => expect(api.fetchSettings).toHaveBeenCalled());
    expect(container.textContent).toBe('');
  });

  it('shows the available version when an update exists', async () => {
    vi.mocked(api.fetchSettings).mockResolvedValue({
      ...base,
      latest_version: '2.2.0',
      update_available: true,
    });
    renderWithProviders(<UpdateBanner />);
    expect(await screen.findByText('v2.2.0')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /release notes/i })).toBeInTheDocument();
  });

  it('stays hidden for a version already dismissed', async () => {
    localStorage.setItem('runway:update-dismissed:2.2.0', '1');
    vi.mocked(api.fetchSettings).mockResolvedValue({
      ...base,
      latest_version: '2.2.0',
      update_available: true,
    });
    const { container } = renderWithProviders(<UpdateBanner />);
    await waitFor(() => expect(api.fetchSettings).toHaveBeenCalled());
    expect(container.textContent).toBe('');
  });

  it('dismiss hides the banner and persists per-version', async () => {
    vi.mocked(api.fetchSettings).mockResolvedValue({
      ...base,
      latest_version: '2.2.0',
      update_available: true,
    });
    renderWithProviders(<UpdateBanner />);
    await screen.findByText('v2.2.0');

    await userEvent.click(screen.getByRole('button', { name: /dismiss/i }));

    expect(screen.queryByText('v2.2.0')).not.toBeInTheDocument();
    expect(localStorage.getItem('runway:update-dismissed:2.2.0')).toBe('1');
  });

  it('snoozes for seven days across remounts and reappears at expiry', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-01-01T00:00:00Z'));
    const deadline = Date.now() + weekMs;
    const first = renderAvailableUpdate();

    fireEvent.click(screen.getByRole('button', { name: 'Remind me later' }));
    expect(screen.queryByText('v2.2.0')).not.toBeInTheDocument();
    expect(localStorage.getItem(snoozeKey)).toBe(String(deadline));
    first.unmount();

    vi.setSystemTime(deadline - 1);
    const remount = renderAvailableUpdate();
    expect(screen.queryByText('v2.2.0')).not.toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(screen.getByText('v2.2.0')).toBeInTheDocument();
    remount.unmount();

    renderAvailableUpdate();
    expect(screen.getByText('v2.2.0')).toBeInTheDocument();
  });

  it('honors permanent dismissal after a stored snooze expires', async () => {
    vi.useFakeTimers();
    const deadline = Date.now() + weekMs;
    localStorage.setItem(snoozeKey, String(deadline));
    localStorage.setItem('runway:update-dismissed:2.2.0', '1');
    renderAvailableUpdate();
    await act(() => vi.advanceTimersByTimeAsync(weekMs));
    expect(screen.queryByText('v2.2.0')).not.toBeInTheDocument();
  });

  it('shows a newer version while the previous version is snoozed', () => {
    localStorage.setItem(snoozeKey, String(Date.now() + weekMs));
    renderAvailableUpdate('2.3.0');
    expect(screen.getByText('v2.3.0')).toBeInTheDocument();
  });

  it('hides for the mounted banner when storage is unavailable', () => {
    const unavailable = () => {
      throw new Error('Storage unavailable');
    };
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(unavailable);
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(unavailable);
    renderAvailableUpdate();
    fireEvent.click(screen.getByRole('button', { name: 'Remind me later' }));
    expect(screen.queryByText('v2.2.0')).not.toBeInTheDocument();
  });
});
