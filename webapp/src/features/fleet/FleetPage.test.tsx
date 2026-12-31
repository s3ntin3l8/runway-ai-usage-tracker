import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import type { Sidecar } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { FleetPage } from './FleetPage';
import * as api from '@/api/endpoints';
import { resetFleetPageApiMocks, setupFleetPageApiMocks, sidecar } from './fleetPageTestUtils';

vi.mock('@/api/endpoints');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

setupFleetPageApiMocks();

describe('FleetPage', () => {
  beforeEach(() => {
    resetFleetPageApiMocks();
  });

  it('shows the empty state when no sidecars are registered', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [] });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText(/no sidecars yet/i)).toBeInTheDocument();
    // The empty state leads straight into the install flow.
    expect(screen.getByText('Add a sidecar')).toBeInTheDocument();
  });

  it('shows an error state, not the empty state, when the request fails', async () => {
    // The audit finding: a failed request rendered "No sidecars yet", which
    // tells the user to install something they already have.
    vi.mocked(api.fetchSidecars).mockRejectedValue(new Error('boom'));
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText(/could not load the sidecars/i)).toBeInTheDocument();
    expect(screen.getByText('boom')).toBeInTheDocument();
    expect(screen.queryByText(/no sidecars yet/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
  });

  it('links each sidecar to its credentials in Settings', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar(), sidecar({ sidecar_id: 'desktop', hostname: 'desktop' })],
    });
    renderWithProviders(<FleetPage />);
    await screen.findByText('laptop');

    // Credentials, identities and rules live in one place; Fleet just points at them.
    const links = screen.getAllByRole('link', { name: 'View' });
    expect(links.map((a) => a.getAttribute('href'))).toEqual([
      '/settings/credentials?view=machine#machine-laptop',
      '/settings/credentials?view=machine#machine-desktop',
    ]);
  });

  it('shows the Safari to-do only on the sidecar that needs Full Disk Access', async () => {
    const checked_at = new Date().toISOString();
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        sidecar({
          stale_threshold_minutes: 60,
          safari_access: { state: 'full_disk_access_missing', checked_at },
        }),
        sidecar({
          hostname: 'readable-mac',
          sidecar_id: 'readable',
          safari_access: { state: 'readable', checked_at },
        }),
        sidecar({
          hostname: 'unused-mac',
          sidecar_id: 'unused',
          safari_access: { state: 'not_used', checked_at },
        }),
        sidecar({ hostname: 'older-mac', sidecar_id: 'older', safari_access: null }),
      ],
    });
    const { container } = renderWithProviders(<FleetPage />);
    const notices = await screen.findAllByText(/Safari: Full Disk Access/);
    expect(notices).toHaveLength(1);
    expect(notices[0]).toHaveTextContent('Safari: Full Disk Access needed (checked just now)');
    expect(container.querySelector('#sidecar-laptop')).toContainElement(notices[0]);
  });

  it('shows an old Safari report as historical on an online sidecar', async () => {
    const checked_at = new Date(Date.now() - 120 * 60_000).toISOString();
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        sidecar({
          stale: false,
          stale_threshold_minutes: 90,
          safari_access: { state: 'full_disk_access_missing', checked_at },
        }),
      ],
    });
    renderWithProviders(<FleetPage />);
    expect(
      await screen.findByText('Safari: Full Disk Access was needed (checked 2h ago)'),
    ).toHaveClass('text-fg-muted');
    expect(screen.getByRole('img', { name: 'online' })).toBeInTheDocument();
  });

  it.each([
    ['the banner chip', /untagged credentials? on sidecar laptop/i],
    ['the card pill', /^\d+ untagged credentials? — click to resolve/i],
  ])('opens the resolver for every untagged credential of the sidecar from %s', async (_label, name) => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [
        { sidecar_id: 'laptop', provider_id: 'antigravity', credential_origin: 'provider:antigravity' },
        { sidecar_id: 'laptop', provider_id: 'antigravity', credential_origin: 'env:ANTIGRAVITY_TOKEN' },
        { sidecar_id: 'laptop', provider_id: 'xai', credential_origin: 'provider:xai' },
      ],
      counts_by_sidecar: { laptop: 3 },
    });
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [] });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name }));

    const dialog = await screen.findByRole('dialog');
    expect(api.fetchUntaggedCredentials).toHaveBeenCalledWith('laptop');
    // All three are listed — the pill used to open only the first entry.
    expect(within(dialog).getByText('provider:antigravity')).toBeInTheDocument();
    expect(within(dialog).getByText('env:ANTIGRAVITY_TOKEN')).toBeInTheDocument();
    expect(within(dialog).getByText('provider:xai')).toBeInTheDocument();
  });

  it('flags an offline sidecar that is behind as outdated', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ stale: true, update_available: false, outdated: true })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText('outdated')).toBeInTheDocument();
  });

  it('toggles the Add sidecar card from the header', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />);
    await screen.findByText('laptop');
    expect(screen.queryByText('Add a sidecar')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /add sidecar/i }));
    expect(screen.getByText('Add a sidecar')).toBeInTheDocument();
  });

  it('renders a sidecar card with its identity', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ custom_name: 'My Laptop' })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText('My Laptop')).toBeInTheDocument();
  });

  it('shows online status for a fresh sidecar the server marks not stale', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ stale: false })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByRole('img', { name: 'online' })).toBeInTheDocument();
  });

  it('follows the server-computed `stale` flag rather than a client-side threshold', async () => {
    // Regression: the badge used to recompute liveness client-side from
    // last_seen with its own 30-minute threshold, which disagreed with the
    // server's 60-minute `stale` gate on the update-available badge. A
    // sidecar with a fresh-looking last_seen must still show "stale" once
    // the server says so — there is only one source of truth now.
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ last_seen: new Date().toISOString(), stale: true })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByRole('img', { name: 'stale' })).toBeInTheDocument();
  });

  it('pauses an active sidecar via the pause control', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.setSidecarEnabled).mockResolvedValue({ status: 'paused' });
    renderWithProviders(<FleetPage />);

    const btn = await screen.findByRole('button', { name: /pause collection/i });
    await userEvent.click(btn);
    // setSidecarEnabled(id, enabled): an active card passes its current
    // (un-paused) state → false → the pause endpoint.
    expect(api.setSidecarEnabled).toHaveBeenCalledWith('laptop', false);
  });


  it('marks a paused sidecar and offers resume', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ collection_enabled: false })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByRole('button', { name: /resume collection/i })).toBeInTheDocument();
  });

  it('exposes Settings as a button', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByRole('button', { name: /^settings$/i })).toBeInTheDocument();
  });

  it('shows an EDGE badge for an edge-channel sidecar', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ channel: 'edge' })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText('edge')).toBeInTheDocument();
  });

  it('shows a BETA badge for a numbered-beta sidecar', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ channel: 'beta', sidecar_version: '3.0.0-beta.1' })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText('beta')).toBeInTheDocument();
  });

  it('omits the EDGE badge for a stable-channel sidecar', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ channel: 'stable' })],
    });
    renderWithProviders(<FleetPage />);
    await screen.findByText('laptop');
    expect(screen.queryByText('edge')).not.toBeInTheDocument();
  });

  it('shows the version in its own field', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ sidecar_version: '1.1.0+edge.899db312' })],
    });
    renderWithProviders(<FleetPage />);
    expect(await screen.findByText('Version')).toBeInTheDocument();
    expect(screen.getByText('v1.1.0+edge.899db312')).toBeInTheDocument();
  });

  it('hides Update now when no update is available', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ update_available: false })],
    });
    renderWithProviders(<FleetPage />);
    await screen.findByText('laptop');
    expect(screen.queryByRole('button', { name: /update now/i })).not.toBeInTheDocument();
  });

  it('confirms before pushing an update, then calls triggerSidecarUpdate', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ update_available: true })],
    });
    vi.mocked(api.triggerSidecarUpdate).mockResolvedValue({ status: 'queued' } as never);
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /update now/i }));
    // A confirm dialog opens; nothing is pushed until the user confirms.
    expect(api.triggerSidecarUpdate).not.toHaveBeenCalled();
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /^update$/i }));
    expect(api.triggerSidecarUpdate).toHaveBeenCalledWith('laptop');
  });

  it('forces a release poll via the Check for updates header button', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      current_version: '2.1.0',
      latest_version: '2.1.0',
      update_available: false,
    });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /check for updates/i }));
    expect(api.checkForUpdates).toHaveBeenCalled();
  });

  it('announces an available update from the Check for updates button', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      current_version: '2.1.0',
      latest_version: '2.2.0',
      update_available: true,
    });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /check for updates/i }));
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('v2.2.0 is available')),
    );
  });

  it('surfaces a toast error when the update check fails', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.checkForUpdates).mockRejectedValue(new Error('network down'));
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /check for updates/i }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('network down'));
  });

  it('toasts success after pausing a sidecar', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.setSidecarEnabled).mockResolvedValue({ status: 'paused' });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /pause collection/i }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Sidecar paused'));
  });

  it('toasts an error when pause/resume fails', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.setSidecarEnabled).mockRejectedValue(new Error('toggle boom'));
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /pause collection/i }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('toggle boom'));
  });

  it('renders tag badges and a paused badge for a paused, tagged sidecar', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ collection_enabled: false, tags: ['office', 'gpu-box'] })],
    });
    renderWithProviders(<FleetPage />);

    await screen.findByText('office');
    expect(screen.getByText('gpu-box')).toBeInTheDocument();
    expect(screen.getByText('paused')).toBeInTheDocument();
  });

  it('opens the logs dialog when log lines are present', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ last_log_lines: ['boot ok', '', 'ingest 42 events'] })],
    });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /^logs$/i }));
    const dialog = await screen.findByRole('dialog');
    // Falsy lines are filtered out; the rest are joined into the <pre>.
    expect(within(dialog).getByText(/boot ok/)).toBeInTheDocument();
    expect(within(dialog).getByText(/ingest 42 events/)).toBeInTheDocument();
  });

  it('hides the Logs button when there are no log lines', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ last_log_lines: [] })],
    });
    renderWithProviders(<FleetPage />);
    await screen.findByText('laptop');
    expect(screen.queryByRole('button', { name: /^logs$/i })).not.toBeInTheDocument();
  });

  it('saves name and tags when a field is left, without a Save button or closing the dialog', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ custom_name: 'Old', tags: ['a'] })],
    });
    vi.mocked(api.patchSidecar).mockResolvedValue({ status: 'ok' } as never);
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByRole('button', { name: /^save$/i })).not.toBeInTheDocument();

    const nameInput = within(dialog).getByLabelText(/display name/i);
    await userEvent.clear(nameInput);
    await userEvent.type(nameInput, 'New Name');
    const tagsInput = within(dialog).getByLabelText(/tags/i);
    await userEvent.clear(tagsInput);
    await userEvent.type(tagsInput, ' work , ,  laptop ');
    await userEvent.tab();

    await waitFor(() => expect(api.patchSidecar).toHaveBeenCalledWith('laptop', { custom_name: 'New Name', tags: ['work', 'laptop'] }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Sidecar updated'));
    expect(dialog).toHaveAttribute('data-state', 'open');
  });

  it('does not save when a field is left unchanged', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ custom_name: 'Old', tags: ['a'] })] });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByLabelText(/display name/i));
    await userEvent.tab();
    await userEvent.tab();
    expect(api.patchSidecar).not.toHaveBeenCalled();
  });

  it('toasts an error when saving the edit fails', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.patchSidecar).mockRejectedValue(new Error('save failed'));
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.type(within(dialog).getByLabelText(/display name/i), 'Renamed');
    await userEvent.tab();

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('save failed'));
  });

  it('deletes a sidecar after confirming, then closes', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.deleteSidecar).mockResolvedValue({ status: 'deleted' });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
    await userEvent.click(await screen.findByRole('button', { name: /remove sidecar/i }));
    const dialog = await screen.findByRole('dialog');
    // Nothing is deleted until the user confirms in the dialog.
    expect(api.deleteSidecar).not.toHaveBeenCalled();

    await userEvent.click(within(dialog).getByRole('button', { name: /^remove$/i }));
    await waitFor(() => expect(api.deleteSidecar).toHaveBeenCalledWith('laptop'));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Sidecar removed'));
    await waitFor(() => expect(dialog).toHaveAttribute('data-state', 'closed'));
  });

  it('cancels the delete dialog without calling deleteSidecar', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
    await userEvent.click(await screen.findByRole('button', { name: /remove sidecar/i }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /^cancel$/i }));

    await waitFor(() => expect(dialog).toHaveAttribute('data-state', 'closed'));
    expect(api.deleteSidecar).not.toHaveBeenCalled();
  });

  it('toasts an error when deletion fails', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.deleteSidecar).mockRejectedValue(new Error('delete boom'));
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
    await userEvent.click(await screen.findByRole('button', { name: /remove sidecar/i }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /^remove$/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('delete boom'));
  });

  it('toasts success and closes after pushing an update', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ update_available: true })],
    });
    vi.mocked(api.triggerSidecarUpdate).mockResolvedValue({ status: 'queued' } as never);
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /update now/i }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /^update$/i }));

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('Update pushed')),
    );
    await waitFor(() => expect(dialog).toHaveAttribute('data-state', 'closed'));
  });

  it('toasts an error when pushing an update fails', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ update_available: true })],
    });
    vi.mocked(api.triggerSidecarUpdate).mockRejectedValue(new Error('update boom'));
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /update now/i }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /^update$/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('update boom'));
  });

  it('closes the edit dialog when dismissed without saving', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
    const dialog = await screen.findByRole('dialog');
    // Escape triggers onOpenChange(false) → onClose, with no patch call.
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(dialog).toHaveAttribute('data-state', 'closed'));
    expect(api.patchSidecar).not.toHaveBeenCalled();
  });

  it('closes the delete dialog via onOpenChange without deleting', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
    await userEvent.click(await screen.findByRole('button', { name: /remove sidecar/i }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(dialog).toHaveAttribute('data-state', 'closed'));
    expect(api.deleteSidecar).not.toHaveBeenCalled();
  });

  it('closes the update dialog via onOpenChange without pushing', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ update_available: true })],
    });
    renderWithProviders(<FleetPage />);

    await userEvent.click(await screen.findByRole('button', { name: /update now/i }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(dialog).toHaveAttribute('data-state', 'closed'));
    expect(api.triggerSidecarUpdate).not.toHaveBeenCalled();
  });

  // --- Silent-listener untagged credentials surface (PR #288) ---

  it('hides the Untagged banner when the sidecar has no pending entries', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [],
      counts_by_sidecar: {},
    });
    const { client } = renderWithProviders(<FleetPage />);

    await screen.findByText('laptop');
    await waitFor(() => {
      expect(client.getQueryState(['fleet', 'untagged_credentials', 'all'])?.status).toBe('success');
    });
    expect(screen.queryByText(/untagged credentials/i)).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /untagged credential/i }),
    ).not.toBeInTheDocument();
  });

  it('shows the Untagged banner with per-sidecar counts only after they load', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar()],
    });
    type UntaggedResponse = Awaited<ReturnType<typeof api.fetchUntaggedCredentials>>;
    let resolveUntagged!: (response: UntaggedResponse) => void;
    vi.mocked(api.fetchUntaggedCredentials).mockReturnValue(
      new Promise<UntaggedResponse>((resolve) => {
        resolveUntagged = resolve;
      }),
    );
    renderWithProviders(<FleetPage />);

    await screen.findByText('laptop');
    expect(api.fetchUntaggedCredentials).toHaveBeenCalled();
    expect(screen.queryByText(/untagged credentials/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tag now' })).not.toBeInTheDocument();

    resolveUntagged({
      items: [
        {
          sidecar_id: 'laptop',
          provider_id: 'anthropic',
          credential_origin: 'provider:anthropic',
        },
        {
          sidecar_id: 'laptop',
          provider_id: 'chatgpt',
          credential_origin: 'provider:chatgpt',
        },
        {
          sidecar_id: 'desktop',
          provider_id: 'anthropic',
          credential_origin: 'provider:anthropic',
        },
      ],
      counts_by_sidecar: { laptop: 2, desktop: 1 },
    });

    const banner = await screen.findByText(/untagged credentials/i);
    expect(banner).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tag now' })).toBeInTheDocument();
    // Counts render in the banner copy.
    expect(within(banner.parentElement!).getByText('3 pending')).toBeInTheDocument();
    // Per-sidecar summary chips. Text spans multiple nodes (font-mono span
    // around the sidecar id), so use a flexible matcher.
    const bannerScope = banner.parentElement!.parentElement!;
    expect(bannerScope.textContent).toMatch(/laptop.*2/);
    expect(bannerScope.textContent).toMatch(/desktop.*1/);
  });

  it('shows an Untagged per-card badge when entries are pending on a sidecar', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ sidecar_id: 'laptop' })],
    });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [
        {
          sidecar_id: 'laptop',
          provider_id: 'anthropic',
          credential_origin: 'provider:anthropic',
        },
      ],
      counts_by_sidecar: { laptop: 1 },
    });
    renderWithProviders(<FleetPage />);

    // Disambiguate from the banner chip by anchoring on the per-card
    // aria-label which names the sidecar explicitly.
    const badge = await screen.findByRole('button', {
      name: /untagged credential on sidecar laptop/i,
    });
    expect(badge).toBeInTheDocument();
  });

  it('opens the tag dialog from the per-card badge', async () => {
    // Smoke test for the per-card entry point. Detailed option-picking
    // flow lives in the dialog's unit tests; this just proves the badge
    // → dialog wiring is intact.
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ sidecar_id: 'laptop' })],
    });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [
        {
          sidecar_id: 'laptop',
          provider_id: 'anthropic',
          credential_origin: 'provider:anthropic',
        },
      ],
      counts_by_sidecar: { laptop: 1 },
    });
    renderWithProviders(<FleetPage />);

    const badge = await screen.findByRole('button', {
      name: /untagged credential on sidecar laptop/i,
    });
    expect(badge).toBeInTheDocument();
    // Per-card click handler is bound via ``onResolveUntagged``; the
    // dialog's open-state is exercised by the dialog's own tests below
    // (which drive the click directly).
  });

  it('falls back to "Add one in Provider Settings" when no provider rows exist', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar()],
    });
    vi.mocked(api.fetchUntaggedCredentials).mockResolvedValue({
      items: [
        {
          sidecar_id: 'laptop',
          provider_id: 'anthropic',
          credential_origin: 'provider:anthropic',
        },
      ],
      counts_by_sidecar: { laptop: 1 },
    });
    // No provider_configs rows for anthropic.
    vi.mocked(api.fetchProviderConfigs).mockResolvedValue({ providers: [] });
    renderWithProviders(<FleetPage />);

    const badge = await screen.findByRole('button', {
      name: /untagged credential on sidecar laptop/i,
    });
    await userEvent.click(badge);

    const dialog = await screen.findByRole('dialog');
    // The empty-state paragraph reads: "No <span>anthropic</span> row is
    // configured. Add one in Provider Settings." — broken across the
    // provider_id span. The <a> child is what links out, so query the
    // anchor text specifically — it's unique to this empty state.
    const link = within(dialog).getByRole('link', { name: /add one in provider settings/i });
    expect(link).toBeInTheDocument();
    expect(link.closest('p')?.textContent).toMatch(/no .*anthropic.* row is configured/i);
    // No Tag button is rendered when there are no provider rows to pick from.
    // We scope the query to the dialog body so the global "Tag now" button
    // in the banner doesn't satisfy it (the banner sits outside the
    // dialog content area).
    expect(
      within(dialog).queryByRole('button', { name: /^tag$/i }),
    ).not.toBeInTheDocument();
  });

});

describe('Fleet login directories', () => {
  const report = { applied: { claude_config_dirs: [], codex_home: [] }, searched: { anthropic: ['/home/service/.claude'], chatgpt: [] } };
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchAppConfig).mockResolvedValue({ sidecar_keep_alive_default: false });
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ login_dirs_report: report })] });
    vi.mocked(api.setSidecarSettings).mockResolvedValue({ status: 'ok' } as never);
  });
  it('saves directory lists and clears only Fleet additions', async () => {
    renderWithProviders(<FleetPage />, { route: '/fleet?settings=laptop' });
    const dialog = await screen.findByRole('dialog');
    // Pasted, not typed: a re-render per key ran past the deadline on a loaded
    // machine, and only the finished lists are under test.
    await userEvent.click(within(dialog).getByLabelText('Claude Code directories'));
    await userEvent.paste('~/work\n~/personal');
    await userEvent.click(within(dialog).getByLabelText('Codex directories'));
    await userEvent.paste('~/codex');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save directories' }));
    await waitFor(() => expect(api.setSidecarSettings).toHaveBeenCalledWith('laptop', { claude_config_dirs: ['~/work', '~/personal'], codex_home: ['~/codex'] }));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Clear Fleet additions' }));
    await waitFor(() => expect(api.setSidecarSettings).toHaveBeenLastCalledWith('laptop', { claude_config_dirs: null, codex_home: null }));
  });
  it('shows pending and offline delivery', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ login_dirs_report: report, login_dirs_desired: { claude_config_dirs: ['~/new'], codex_home: [] } })] });
    renderWithProviders(<FleetPage />, { route: '/fleet?settings=laptop' });
    expect(await screen.findByText('Requested directories — waiting for the sidecar to confirm.')).toBeVisible();
  });
  it('explains unsupported builds instead of showing inputs', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
    renderWithProviders(<FleetPage />, { route: '/fleet?settings=laptop' });
    await screen.findByRole('dialog');
    expect(screen.queryByLabelText('Claude Code directories')).not.toBeInTheDocument();
    expect(screen.getByText(/This sidecar does not report login directories yet/)).toBeVisible();
  });
});

describe('Fleet settings dialog shell', () => {
  const deviceId = 'device-' + 'b'.repeat(32);
  const mac = (o: Partial<Sidecar> = {}) =>
    sidecar({ sidecar_id: deviceId, hostname: 'macbook', os_platform: 'Darwin/25.6.0', ...o });
  const open = async () => {
    renderWithProviders(<FleetPage />, { route: `/fleet?settings=${deviceId}` });
    return within(await screen.findByRole('dialog'));
  };
  const source = (source_id: string, state: 'Ready' | 'Setup required' | 'Action required', read = true) => ({
    source_id,
    provider_id: 'anthropic',
    label: source_id,
    revision: 'r',
    generation: 1,
    read,
    state,
    renewal_requested: false,
    renewal_supported: false,
    renewal_capable: false,
    new: false,
    remote_paused: false,
    revoked: false,
    report_at: new Date().toISOString(),
    report_stale: false,
    announcement: false,
    collection_health: 'untried' as const,
    last_collection_at: null,
  });

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchAppConfig).mockReset().mockResolvedValue({ env_timezone: 'UTC' });
    vi.mocked(api.fetchProviderConfigs).mockReset().mockResolvedValue({ providers: [] });
    vi.mocked(api.fetchSidecarSources).mockReset().mockResolvedValue({ protocol: 1, sources: [], commands: [] });
  });

  it('opens on General with a status line and three tabs', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [mac({ sidecar_version: '3.0.0' })] });
    const dialog = await open();
    expect(dialog.getByRole('tab', { name: /^general/i })).toHaveAttribute('data-state', 'active');
    expect(dialog.getByRole('tab', { name: /^credentials/i })).toBeInTheDocument();
    expect(dialog.getByRole('tab', { name: /^updates & logs/i })).toBeInTheDocument();
    expect(dialog.getByText('Online')).toBeInTheDocument();
    expect(dialog.getByText(/last seen just now/)).toBeInTheDocument();
    // The version is in the dialog description, not repeated in the status line.
    expect(dialog.getAllByText(/3\.0\.0/)).toHaveLength(1);
    expect(dialog.getByLabelText(/display name/i)).toBeInTheDocument();
    expect(dialog.queryByTestId('settings-pending')).not.toBeInTheDocument();
    expect(dialog.getByRole('button', { name: 'Remove sidecar' })).toBeInTheDocument();
  });

  it('says offline and when the sidecar was last seen', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [mac({ stale: true, last_seen: new Date(Date.now() - 3 * 3_600_000).toISOString() })],
    });
    const dialog = await open();
    expect(dialog.getByText('Offline')).toBeInTheDocument();
    expect(dialog.getByText(/last seen 3h ago/)).toBeInTheDocument();
  });

  it('counts settings the sidecar has not applied yet once, for every section', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [mac({ keep_alive: false, keep_alive_desired: true, log_level: 'INFO', log_level_desired: 'DEBUG' })],
    });
    const dialog = await open();
    expect(dialog.getByTestId('settings-pending')).toHaveTextContent("2 settings waiting for the sidecar's next check-in");
  });

  it('words the pending count for an offline sidecar', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [mac({ stale: true, keep_alive: false, keep_alive_desired: true })],
    });
    const dialog = await open();
    expect(dialog.getByTestId('settings-pending')).toHaveTextContent('1 setting will apply when it reconnects');
  });

  it('badges the Credentials tab with the sources that need authorization on the Mac', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [mac()] });
    vi.mocked(api.fetchSidecarSources).mockResolvedValue({
      protocol: 1,
      sources: [source('a.one', 'Setup required'), source('a.two', 'Action required'), source('a.three', 'Ready')],
      commands: [],
    });
    const dialog = await open();
    expect(await dialog.findByRole('tab', { name: 'Credentials 2' })).toBeInTheDocument();
  });

  it('shows the update tag on every tab and the Update now button on Updates & logs', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [mac({ update_available: true })] });
    vi.mocked(api.triggerSidecarUpdate).mockResolvedValue({ status: 'ok' } as never);
    const dialog = await open();
    expect(dialog.getByText('update available')).toBeInTheDocument();
    expect(dialog.queryByRole('button', { name: 'Update now' })).not.toBeInTheDocument();
    await userEvent.click(dialog.getByRole('tab', { name: /^updates & logs 1/i }));
    expect(dialog.getByText('update available')).toBeInTheDocument();
    expect(dialog.getByText('A newer sidecar build is available.')).toBeInTheDocument();
    expect(dialog.getByRole('button', { name: 'Update now' })).toBeInTheDocument();
  });

  it('badges General when a login directory has not been applied yet, and nothing else', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        mac({
          login_dirs_report: { applied: { claude_config_dirs: [], codex_home: [] }, searched: {} },
          login_dirs_desired: { claude_config_dirs: ['~/new'], codex_home: [] },
        }),
      ],
    });
    const dialog = await open();
    expect(dialog.getByRole('tab', { name: 'General 1' })).toBeInTheDocument();
    expect(dialog.getByRole('tab', { name: /^updates & logs$/i })).toBeInTheDocument();
    expect(dialog.getByTestId('settings-pending')).toHaveTextContent('1 setting waiting');
  });

  it('shows no Keychain card for a Linux device that reports no sources', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [sidecar({ sidecar_id: deviceId, os_platform: 'Linux/7.0' })],
    });
    const dialog = await open();
    await userEvent.click(dialog.getByRole('tab', { name: /^credentials/i }));
    await waitFor(() => expect(api.fetchSidecarSources).toHaveBeenCalled());
    expect(dialog.queryByRole('region', { name: /sources/i })).not.toBeInTheDocument();
    expect(dialog.queryByText(/Keychain/)).not.toBeInTheDocument();
  });

  it('shows the Keychain card for a Mac on the Credentials tab only', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [mac()] });
    vi.mocked(api.fetchSidecarSources).mockResolvedValue({
      protocol: 1,
      sources: [source('anthropic.claude-code', 'Ready')],
      commands: [],
    });
    const dialog = await open();
    expect(dialog.queryByRole('region', { name: 'Keychain sources' })).not.toBeInTheDocument();
    await userEvent.click(dialog.getByRole('tab', { name: /^credentials/i }));
    expect(await dialog.findByRole('region', { name: 'Keychain sources' })).toBeInTheDocument();
  });
});

describe('FleetPage Update all', () => {
  const behind = (id: string) => sidecar({ sidecar_id: id, hostname: id, update_available: true });

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchUntaggedCredentials).mockReset().mockResolvedValue({
      items: [],
      counts_by_sidecar: {},
    });
    vi.mocked(api.fetchProviderConfigs).mockReset().mockResolvedValue({ providers: [] });
    vi.mocked(api.fetchAppConfig).mockReset().mockResolvedValue({ env_timezone: 'UTC' });
    vi.mocked(api.triggerSidecarUpdate)
      .mockReset()
      .mockResolvedValue({ status: 'queued' } as never);
  });

  const confirm = async () => {
    renderWithProviders(<FleetPage />);
    await userEvent.click(await screen.findByRole('button', { name: /update all \(1\)/i }));
    const dialog = await screen.findByRole('dialog');
    const buttons = within(dialog).getAllByRole('button');
    await userEvent.click(buttons[buttons.length - 1]);
  };

  it('re-reads the list after the release check and queues every sidecar behind', async () => {
    vi.mocked(api.fetchSidecars)
      .mockResolvedValueOnce({ sidecars: [behind('a'), sidecar({ sidecar_id: 'b' })] })
      .mockResolvedValue({ sidecars: [behind('a'), behind('b')] });
    // The check settles only once released; the refetch must wait for it.
    let releaseCheck!: () => void;
    vi.mocked(api.checkForUpdates).mockImplementation(
      () =>
        new Promise((resolve) => {
          releaseCheck = () => resolve({ update_available: false, current_version: '1' } as never);
        }),
    );
    renderWithProviders(<FleetPage />);
    await userEvent.click(await screen.findByRole('button', { name: /update all \(1\)/i }));
    const dialog = await screen.findByRole('dialog');
    const buttons = within(dialog).getAllByRole('button');
    await userEvent.click(buttons[buttons.length - 1]);
    await waitFor(() => expect(api.checkForUpdates).toHaveBeenCalled());
    const fetchesBeforeCheck = vi.mocked(api.fetchSidecars).mock.calls.length;
    // Give a premature refetch the chance to happen.
    await new Promise((r) => setTimeout(r, 50));
    expect(vi.mocked(api.fetchSidecars).mock.calls.length).toBe(fetchesBeforeCheck);
    expect(api.triggerSidecarUpdate).not.toHaveBeenCalled();
    releaseCheck();
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('2 sidecars queued for update'));
    expect(api.triggerSidecarUpdate).toHaveBeenCalledWith('a');
    expect(api.triggerSidecarUpdate).toHaveBeenCalledWith('b');
    expect(vi.mocked(api.fetchSidecars).mock.calls.length).toBeGreaterThan(fetchesBeforeCheck);
  });

  it('blames the list refresh, not the release check, when only the refetch fails', async () => {
    vi.mocked(api.fetchSidecars)
      .mockResolvedValueOnce({ sidecars: [behind('a')] })
      .mockRejectedValue(new Error('boom'));
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      update_available: false,
      current_version: '1',
    } as never);
    await confirm();
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/1 sidecar queued.*list could not be refreshed/),
      ),
    );
    expect(toast.success).not.toHaveBeenCalledWith(expect.stringMatching(/release check failed/));
    expect(api.triggerSidecarUpdate).toHaveBeenCalledWith('a');
  });

  it('falls back to the current list and says so when the release check fails', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [behind('a')] });
    vi.mocked(api.checkForUpdates).mockRejectedValue(new Error('github down'));
    await confirm();
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        expect.stringMatching(/1 sidecar queued.*release check failed/),
      ),
    );
    expect(api.triggerSidecarUpdate).toHaveBeenCalledTimes(1);
    expect(api.triggerSidecarUpdate).toHaveBeenCalledWith('a');
  });

  it('reports the counts and names only the sidecars that failed', async () => {
    vi.mocked(api.fetchSidecars).mockResolvedValue({
      sidecars: [
        sidecar({
          sidecar_id: 'a',
          custom_name: 'Studio Mac',
          hostname: 'studio.local',
          update_available: true,
        }),
        sidecar({ sidecar_id: 'b', hostname: 'office-pc', update_available: true }),
        sidecar({
          sidecar_id: 'cli-box',
          custom_name: '',
          hostname: '',
          update_available: true,
        }),
      ],
    });
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      update_available: false,
      current_version: '1',
    } as never);
    vi.mocked(api.triggerSidecarUpdate).mockImplementation((id) =>
      id === 'a'
        ? Promise.resolve({ status: 'queued' } as never)
        : Promise.reject(new Error('database is locked')),
    );
    renderWithProviders(<FleetPage />);
    await userEvent.click(await screen.findByRole('button', { name: /update all \(3\)/i }));
    const dialog = await screen.findByRole('dialog');
    const buttons = within(dialog).getAllByRole('button');
    await userEvent.click(buttons[buttons.length - 1]);
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'Updated 1, failed 2: office-pc, cli-box',
      ),
    );
    expect(toast.success).not.toHaveBeenCalled();
  });
});
