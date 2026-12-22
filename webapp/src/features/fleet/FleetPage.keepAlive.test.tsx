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

  describe('keep-alive switch', () => {
    // Keep-alive lives in the sidecar's Settings dialog; open it once, then find the switch.
    const keepAliveSwitch = async () => {
      if (!screen.queryByRole('dialog')) {
        await userEvent.click(await screen.findByRole('button', { name: /^settings$/i }));
      }
      await userEvent.click(await screen.findByRole('tab', { name: /^credentials/i }));
      return screen.findByRole('switch', { name: /keep logins alive/i });
    };
    const dlg = () => within(screen.getByRole('dialog'));
    const chooseLogin = async (name: RegExp, option: string) => {
      await userEvent.click(await screen.findByRole('combobox', { name }));
      await userEvent.click(await screen.findByRole('option', { name: option }));
    };
    const resolveOk = (desired: boolean | null) =>
      vi.mocked(api.setSidecarKeepAlive).mockResolvedValue({
        status: 'ok',
        keep_alive_desired: desired,
      });

    it('is a labeled switch with a visible description and status, not an icon button', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ keep_alive: false })] });
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).toHaveAttribute('aria-checked', 'false');
      expect(screen.getByText('Keep logins alive')).toBeInTheDocument();
      expect(screen.getByText(/Antigravity \(agy\), Claude Code, Codex \(ChatGPT\), MiniMax Code and xAI \(Grok\) logins itself/)).toBeVisible();
      expect(dlg().getByText('Off.')).toBeVisible();
      expect(screen.queryByRole('button', { name: /turn keep-alive/i })).not.toBeInTheDocument();
    });

    it('shows a sidecar as on by the fleet default, pending until it confirms', async () => {
      vi.mocked(api.fetchAppConfig).mockResolvedValue({
        env_timezone: 'UTC',
        sidecar_keep_alive_default: true,
      });
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ keep_alive: false })] });
      renderWithProviders(<FleetPage />);

      // The fleet default arrives with the (separately cached) app config.
      expect(await screen.findByText(/On by the fleet default/)).toBeVisible();
      expect(await keepAliveSwitch()).toHaveAttribute('aria-checked', 'true');
    });

    describe('per-login keep-alive', () => {
      const loginSelect = (name: RegExp) => screen.findByRole('combobox', { name });
      const open = async () => {
        await keepAliveSwitch();
      };

      it('lists every login with its override and what it is running', async () => {
        vi.mocked(api.fetchSidecars).mockResolvedValue({
          sidecars: [
            sidecar({
              keep_alive: true,
              keep_alive_providers: { xai: true, chatgpt: false },
              keep_alive_desired_providers: { chatgpt: false },
            }),
          ],
        });
        renderWithProviders(<FleetPage />);
        await open();

        expect(await loginSelect(/xAI \(Grok\) keep-alive/)).toHaveTextContent('Follow sidecar (on)');
        expect(screen.getByRole('combobox', { name: /Codex \(ChatGPT\) keep-alive/ })).toHaveTextContent('Always off');
        expect(screen.getByRole('combobox', { name: /Claude Code keep-alive/ })).toHaveTextContent('Follow sidecar (on)');
        expect(screen.getByRole('combobox', { name: /Antigravity \(agy\) keep-alive/ })).toBeEnabled();
        expect(screen.getByText('running')).toBeVisible();
      });

      it('sends the login id with the chosen override, and null to follow the sidecar again', async () => {
        vi.mocked(api.fetchSidecars).mockResolvedValue({
          sidecars: [sidecar({ keep_alive: false, keep_alive_providers: { xai: false } })],
        });
        vi.mocked(api.setSidecarKeepAlive).mockResolvedValue({
          status: 'ok',
          keep_alive_desired: null,
        });
        renderWithProviders(<FleetPage />);
        await open();

        await chooseLogin(/xAI \(Grok\) keep-alive/, 'Always on');
        expect(api.setSidecarKeepAlive).toHaveBeenLastCalledWith('laptop', true, 'xai');
        await waitFor(() =>
          expect(toast.success).toHaveBeenCalledWith(
            "xAI (Grok) keep-alive on — applies on the sidecar's next check-in",
          ),
        );

        await chooseLogin(/Codex/, 'Always off');
        expect(api.setSidecarKeepAlive).toHaveBeenLastCalledWith('laptop', false, 'chatgpt');
      });

      it('clears one login override with null', async () => {
        vi.mocked(api.fetchSidecars).mockResolvedValue({
          sidecars: [
            sidecar({
              keep_alive: true,
              keep_alive_providers: { xai: false },
              keep_alive_desired_providers: { xai: false },
            }),
          ],
        });
        vi.mocked(api.setSidecarKeepAlive).mockResolvedValue({
          status: 'ok',
          keep_alive_desired: null,
        });
        renderWithProviders(<FleetPage />);
        await open();

        await chooseLogin(/xAI \(Grok\) keep-alive/, 'Follow sidecar (on)');
        expect(api.setSidecarKeepAlive).toHaveBeenLastCalledWith('laptop', null, 'xai');
        await waitFor(() =>
          expect(toast.success).toHaveBeenCalledWith(
            "xAI (Grok) follows the sidecar's keep-alive setting — applies on the sidecar's next check-in",
          ),
        );
      });

      it('explains instead of showing dead selects for a sidecar that does not report them', async () => {
        vi.mocked(api.fetchSidecars).mockResolvedValue({
          sidecars: [sidecar({ keep_alive: true })], // reports keep-alive, but not per login
        });
        renderWithProviders(<FleetPage />);
        await open();

        expect(await screen.findByText(/doesn't report per-login keep-alive yet/)).toBeVisible();
        expect(screen.queryByRole('combobox', { name: /keep-alive/ })).not.toBeInTheDocument();
        // Keep-alive, logging and login directories each explain the older build, on their own tab.
        expect(screen.getAllByText(/Update it to a newer build/)).toHaveLength(1);
        await userEvent.click(screen.getByRole('tab', { name: /^updates & logs/i }));
        expect(screen.getAllByText(/Update it to a newer build/)).toHaveLength(1);
        await userEvent.click(screen.getByRole('tab', { name: /^general/i }));
        expect(screen.getAllByText(/Update it to a newer build/)).toHaveLength(1);
      });

      it('is not offered for a sidecar that cannot do keep-alive at all', async () => {
        vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
        renderWithProviders(<FleetPage />);
        await keepAliveSwitch();
        expect(screen.queryByText('Per login')).not.toBeInTheDocument();
      });
    });

    it('shows the keep-alive status on the card without opening Settings', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ keep_alive: true })] });
      renderWithProviders(<FleetPage />);

      expect(await screen.findByTestId('keep-alive-status')).toHaveTextContent(
        /On — this sidecar renews its logins itself/,
      );
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(screen.queryByRole('switch')).not.toBeInTheDocument();
    });

    it('opens that sidecar\'s Settings from /fleet?settings=<id>, once', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar(), sidecar({ sidecar_id: 'desktop', hostname: 'desktop', keep_alive: false })],
      });
      renderWithProviders(<FleetPage />, { route: '/fleet?settings=desktop' });

      const dialog = await screen.findByRole('dialog');
      expect(within(dialog).getByText(/desktop/)).toBeInTheDocument();
      await userEvent.keyboard('{Escape}');
      await waitFor(() => expect(dialog).toHaveAttribute('data-state', 'closed'));
    });

    it('keeps the header to pause (no keep-alive, reset or delete icon buttons)', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false, keep_alive_desired: true })],
      });
      renderWithProviders(<FleetPage />);
      expect(await screen.findByRole('button', { name: /pause collection/i })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /delete sidecar/i })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /use sidecar's own keep-alive/i })).toBeNull();
    });

    it('turns keep-alive on, sending the explicit value', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ keep_alive: false })] });
      resolveOk(true);
      renderWithProviders(<FleetPage />);

      await userEvent.click(await keepAliveSwitch());
      expect(api.setSidecarKeepAlive).toHaveBeenCalledWith('laptop', true);
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith(
          "Keep-alive on — applies on the sidecar's next check-in",
        ),
      );
    });

    it('turns it off for a sidecar running it, and badges the card', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ keep_alive: true })] });
      resolveOk(false);
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).toHaveAttribute('aria-checked', 'true');
      expect(screen.getByText('keep-alive')).toBeInTheDocument();
      expect(dlg().getByText(/On — this sidecar renews its logins itself/)).toBeVisible();
      await userEvent.click(sw);
      expect(api.setSidecarKeepAlive).toHaveBeenCalledWith('laptop', false);
    });

    it('is disabled with an explanation for a sidecar that does not report keep-alive', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).toBeDisabled();
      expect(screen.getByText(/doesn't report keep-alive \(tray app or older build\)/)).toBeVisible();
      await userEvent.click(sw);
      expect(api.setSidecarKeepAlive).not.toHaveBeenCalled();
      expect(screen.queryByText('keep-alive')).not.toBeInTheDocument();
    });

    it('shows a pending request in the status line and the badge', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false, keep_alive_desired: true })],
      });
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).toHaveAttribute('aria-checked', 'true');
      expect(sw).toHaveAttribute('data-pending', 'true');
      expect(dlg().getByText(/Requested on — applies on next check-in/)).toBeVisible();
      expect(screen.getByText('keep-alive on pending')).toBeInTheDocument();
    });

    it('shows a requested-off that a never-reporting sidecar has not confirmed (the invisible case)', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: null, keep_alive_desired: false })],
      });
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).toBeEnabled(); // an override is queued, so it stays actionable
      expect(sw).toHaveAttribute('aria-checked', 'false');
      expect(
        dlg().getByText(/Requested off — waiting for the sidecar to confirm/),
      ).toBeVisible();
      expect(dlg().getByText(/tray app and older builds don't support keep-alive/)).toBeVisible();
      expect(screen.getByText('keep-alive off pending')).toBeInTheDocument();
    });

    it('says a change applies when an offline sidecar reconnects', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false, stale: true })],
      });
      resolveOk(true);
      renderWithProviders(<FleetPage />);

      expect(await screen.findByText(/Sidecar is offline — it applies when it reconnects/)).toBeVisible();
      await userEvent.click(await keepAliveSwitch());
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith(
          'Keep-alive on — applies when the sidecar reconnects',
        ),
      );
    });

    it('is not pending once the sidecar reports the requested value', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: true, keep_alive_desired: true })],
      });
      renderWithProviders(<FleetPage />);

      const sw = await keepAliveSwitch();
      expect(sw).not.toHaveAttribute('data-pending');
      expect(screen.queryByText(/pending/i)).not.toBeInTheDocument();
      expect(screen.getByText('keep-alive')).toBeInTheDocument();
      // The override is still set, so the way back to the sidecar's own setting stays visible.
      expect(
        screen.getByRole('button', { name: /use the sidecar's own setting/i }),
      ).toBeInTheDocument();
    });

    it('keeps the switch and the clear action single-flight while one is in flight', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false, keep_alive_desired: true })],
      });
      vi.mocked(api.setSidecarKeepAlive).mockReturnValue(new Promise(() => {}));
      renderWithProviders(<FleetPage />);

      await userEvent.click(await keepAliveSwitch());

      await waitFor(() =>
        expect(screen.getByRole('button', { name: /use the sidecar's own setting/i })).toBeDisabled(),
      );
      expect(screen.getByRole('switch', { name: /keep logins alive/i })).toBeDisabled();
      expect(api.setSidecarKeepAlive).toHaveBeenCalledTimes(1);
    });

    it("clears an override back to the sidecar's own setting", async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ keep_alive: false, keep_alive_desired: true })],
      });
      resolveOk(null);
      renderWithProviders(<FleetPage />);

      await keepAliveSwitch();
      await userEvent.click(
        await screen.findByRole('button', { name: /use the sidecar's own setting/i }),
      );
      expect(api.setSidecarKeepAlive).toHaveBeenCalledWith('laptop', null);
      await waitFor(() =>
        expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('override cleared')),
      );
    });

    it('offers no way back without an override', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ keep_alive: true })] });
      renderWithProviders(<FleetPage />);
      await keepAliveSwitch();
      expect(
        screen.queryByRole('button', { name: /use the sidecar's own setting/i }),
      ).not.toBeInTheDocument();
    });

    it('toasts the error when the request fails', async () => {
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar({ keep_alive: false })] });
      vi.mocked(api.setSidecarKeepAlive).mockRejectedValue(new Error('keep-alive boom'));
      renderWithProviders(<FleetPage />);

      await userEvent.click(await keepAliveSwitch());
      await waitFor(() => expect(toast.error).toHaveBeenCalledWith('keep-alive boom'));
    });

    it('gives each card an id so other pages can deep-link to it, and scrolls there', async () => {
      const scrollIntoView = vi.fn();
      Element.prototype.scrollIntoView = scrollIntoView;
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar(), sidecar({ sidecar_id: 'desktop', hostname: 'desktop' })],
      });
      renderWithProviders(<FleetPage />, { route: '/fleet#sidecar-desktop' });

      await screen.findAllByRole('button', { name: /^settings$/i });
      const card = document.getElementById('sidecar-desktop');
      expect(card).not.toBeNull();
      expect(document.getElementById('sidecar-laptop')).not.toBeNull();
      await waitFor(() => expect(scrollIntoView).toHaveBeenCalled());
      expect(scrollIntoView.mock.contexts[0]).toBe(card);
    });

    it('scrolls to the linked card once, not again on every poll', async () => {
      const scrollIntoView = vi.fn();
      Element.prototype.scrollIntoView = scrollIntoView;
      vi.mocked(api.fetchSidecars).mockResolvedValue({ sidecars: [sidecar()] });
      const { client } = renderWithProviders(<FleetPage />, { route: '/fleet#sidecar-laptop' });
      await screen.findByRole('button', { name: /^settings$/i });
      await waitFor(() => expect(scrollIntoView).toHaveBeenCalledTimes(1));

      // The 60 s poll returns a fresh array (new last_seen): the page must not snap back.
      vi.mocked(api.fetchSidecars).mockResolvedValue({
        sidecars: [sidecar({ last_seen: new Date(Date.now() + 60_000).toISOString() })],
      });
      await client.invalidateQueries({ queryKey: ['fleet', 'sidecars'] });
      await waitFor(() => expect(api.fetchSidecars).toHaveBeenCalledTimes(2));
      await new Promise((r) => setTimeout(r, 50));
      expect(scrollIntoView).toHaveBeenCalledTimes(1);
    });
  });
});
