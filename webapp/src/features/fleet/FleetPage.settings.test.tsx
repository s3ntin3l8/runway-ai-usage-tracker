import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import { renderWithProviders } from '@/test/utils';
import { FleetPage } from './FleetPage';
import * as api from '@/api/endpoints';
import {
  resetFleetPageApiMocks,
  setupFleetPageApiMocks,
  sidecar,
} from './fleetPageTestUtils';

vi.mock('@/api/endpoints');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

setupFleetPageApiMocks();

describe('FleetPage', () => {
  beforeEach(() => {
    resetFleetPageApiMocks();
  });

  describe('update settings', () => {
    const openSettings = async () => {
      await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
      const dialog = within(await screen.findByRole('dialog'));
      await userEvent.click(await dialog.findByRole('tab', { name: /^updates & logs/i }));
      return dialog;
    };
    const choose = async (name: RegExp, option: string) => {
      await userEvent.click(await screen.findByRole('combobox', { name }));
      await userEvent.click(await screen.findByRole('option', { name: option }));
    };

    it('shows the fleet values as the default and saves an auto-update override', async () => {
      vi.mocked(api.fetchAppConfig).mockResolvedValue({
        env_timezone: 'UTC',
        sidecar_auto_update: true,
        sidecar_update_channel: 'beta',
      });
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
      vi.mocked(api.setSidecarSettings).mockResolvedValue({
        status: 'ok',
        auto_update_desired: false,
        update_channel_desired: null,
        log_level_desired: null,
        effective_auto_update: false,
        effective_update_channel: 'beta',
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(await dialog.findByRole('combobox', { name: 'Auto-update' })).toHaveTextContent(
        'Follow fleet (on)',
      );
      expect(dialog.getByRole('combobox', { name: 'Update channel' })).toHaveTextContent(
        'Follow fleet (beta)',
      );

      await choose(/^Auto-update$/, 'Always off');
      expect(api.setSidecarSettings).toHaveBeenCalledWith('laptop', { auto_update: false });
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith(expect.stringMatching(/Auto-update saved/)),
      );
    });

    it('pins a channel and clears it again with null', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ update_channel_desired: 'edge', effective_update_channel: 'edge' })],
      });
      vi.mocked(api.setSidecarSettings).mockResolvedValue({
        status: 'ok',
        auto_update_desired: null,
        update_channel_desired: null,
        log_level_desired: null,
        effective_auto_update: false,
        effective_update_channel: 'stable',
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(await dialog.findByRole('combobox', { name: 'Update channel' })).toHaveTextContent(
        'Edge',
      );
      await choose(/^Update channel$/, 'Follow fleet (stable)');
      expect(api.setSidecarSettings).toHaveBeenCalledWith('laptop', { update_channel: null });
    });

    it('says so when the sidecar reports something other than what Runway asks for', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [
          sidecar({
            auto_update: false,
            effective_auto_update: true,
            update_channel: 'stable',
            effective_update_channel: 'stable',
          }),
        ],
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      const note = await dialog.findByTestId('update-differs');
      expect(note).toHaveTextContent(/Reports auto-update off \(Runway asks for on\)/);
      expect(note).not.toHaveTextContent(/channel/);
      expect(note).toHaveTextContent(/config\.json/);
    });

    it('badges a card whose channel is pinned or whose auto-update is off', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ update_channel_desired: 'edge', auto_update_desired: false })],
      });
      renderWithProviders(<FleetPage />);

      expect(await screen.findByText('edge')).toBeVisible();
      expect(screen.getByText('no auto-update')).toBeVisible();
    });

    it('shows no mismatch note while the sidecar has not reported yet', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ auto_update: null, effective_auto_update: true })],
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      await dialog.findByRole('combobox', { name: 'Auto-update' });
      expect(dialog.queryByTestId('update-differs')).not.toBeInTheDocument();
    });

    it('replaces the auto-update control for a build that cannot replace itself', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ self_update_capable: false })],
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(await dialog.findByText(/Not supported by this build/)).toBeVisible();
      expect(dialog.queryByRole('combobox', { name: 'Auto-update' })).not.toBeInTheDocument();
      expect(dialog.getByText(/can't replace itself/)).toBeVisible();
    });
  });

  describe('logging', () => {
    const openSettings = async () => {
      await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
      const dialog = within(await screen.findByRole('dialog'));
      await userEvent.click(await dialog.findByRole('tab', { name: /^updates & logs/i }));
      return dialog;
    };
    const saved = (level: 'DEBUG' | null) =>
      vi.mocked(api.setSidecarSettings).mockResolvedValue({
        status: 'ok',
        auto_update_desired: null,
        update_channel_desired: null,
        log_level_desired: level,
        effective_auto_update: false,
        effective_update_channel: 'stable',
      });

    it('raises the level and shows what the sidecar logs at now', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ log_level: 'INFO' })] });
      saved('DEBUG');
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(await dialog.findByText('now INFO')).toBeVisible();
      expect(dialog.getByRole('combobox', { name: 'Log level' })).toHaveTextContent(
        'Use sidecar config',
      );
      await userEvent.click(dialog.getByRole('combobox', { name: 'Log level' }));
      await userEvent.click(await screen.findByRole('option', { name: 'Debug' }));
      expect(api.setSidecarSettings).toHaveBeenCalledWith('laptop', { log_level: 'DEBUG' });
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith(expect.stringMatching(/Log level DEBUG saved/)),
      );
    });

    it('warns that debug stays on, resets it with null, and badges the card', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ log_level: 'DEBUG', log_level_desired: 'DEBUG' })],
      });
      saved(null);
      renderWithProviders(<FleetPage />);

      expect(await screen.findByText('debug logging')).toBeVisible();
      const dialog = await openSettings();
      expect(await dialog.findByText(/stays on until you reset it/)).toBeVisible();
      await userEvent.click(dialog.getByRole('button', { name: /reset to the sidecar/i }));
      expect(api.setSidecarSettings).toHaveBeenCalledWith('laptop', { log_level: null });
    });

    it('says the request is pending while the sidecar still logs at the old level', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ log_level: 'INFO', log_level_desired: 'DEBUG' })],
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(await dialog.findByTestId('log-level-pending')).toHaveTextContent(
        /Requested DEBUG; the sidecar still logs at INFO/,
      );
    });

    it('explains instead of offering the control to a sidecar that does not report its level', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ log_level: null, update_available: true })],
      });
      renderWithProviders(<FleetPage />);

      const dialog = await openSettings();
      expect(await dialog.findByText(/doesn't report its log level yet/)).toBeVisible();
      expect(dialog.queryByRole('combobox', { name: 'Log level' })).not.toBeInTheDocument();
    });
  });
});
