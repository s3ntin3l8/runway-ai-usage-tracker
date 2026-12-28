import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { AppConfig } from '@/api/types';
import { renderWithProviders } from '@/test/utils';
import { SystemSection } from './SystemSection';
import * as api from '@/api/endpoints';
import { toast } from 'sonner';

vi.mock('@/api/endpoints');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const appConfig = (o: Partial<AppConfig> = {}): AppConfig => ({
  browser_preference: 'firefox',
  default_poll_interval_seconds: 120,
  user_timezone: 'Europe/Berlin',
  env_timezone: 'UTC',
  sidecar_update_channel: 'stable',
  ...o,
});

describe('SystemSection', () => {
  beforeEach(() => vi.clearAllMocks());

  it('shows a skeleton while app config loads', () => {
    vi.mocked(api.fetchAppConfig).mockReturnValue(new Promise(() => {}));
    const { container } = renderWithProviders(<SystemSection />);
    expect(container.querySelector('[class*="animate-shimmer"]')).toBeTruthy();
  });

  it('offers no Save button when the config request fails, and retries', async () => {
    vi.mocked(api.fetchAppConfig).mockRejectedValue(new Error('boom'));
    renderWithProviders(<SystemSection />);

    expect(await screen.findByText('Could not load the system settings')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /save/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/timezone/i)).not.toBeInTheDocument();

    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    await userEvent.click(screen.getByRole('button', { name: /retry/i }));

    expect(await screen.findByLabelText(/timezone/i)).toHaveValue('Europe/Berlin');
    expect(screen.getByRole('button', { name: /^save$/i })).toBeEnabled();
  });

  it('populates the form fields from the loaded config', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    renderWithProviders(<SystemSection />);

    expect(await screen.findByLabelText(/timezone/i)).toHaveValue('Europe/Berlin');
    expect(screen.getByLabelText(/default poll interval/i)).toHaveValue(120);
    expect(screen.getByLabelText(/browser preference/i)).toHaveValue('firefox');
  });

  it('resets the edited form fields when the server config changes', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    const { client } = renderWithProviders(<SystemSection />);
    const timezone = await screen.findByLabelText(/timezone/i);
    await userEvent.clear(timezone);
    await userEvent.type(timezone, 'America/New_York');

    act(() => {
      client.setQueryData(['system', 'app-config'], appConfig({ default_poll_interval_seconds: 300 }));
    });

    await waitFor(() => expect(timezone).toHaveValue('Europe/Berlin'));
    expect(screen.getByLabelText(/default poll interval/i)).toHaveValue(300);
    expect(timezone).toHaveFocus();
  });

  it('sends only the field the user changed', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.putAppConfig).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<SystemSection />);

    const tz = await screen.findByLabelText(/timezone/i);
    await userEvent.clear(tz);
    await userEvent.type(tz, 'America/New_York');

    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(vi.mocked(api.putAppConfig).mock.calls[0][0]).toStrictEqual({
      user_timezone: 'America/New_York',
    });
  });

  it.each([
    [/timezone/i, { user_timezone: '' }],
    [/default poll interval/i, { default_poll_interval_seconds: 0 }],
    [/browser preference/i, { browser_preference: '' }],
  ])('sends the clear value for an emptied %s field', async (label, expected) => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.putAppConfig).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<SystemSection />);

    await userEvent.clear(await screen.findByLabelText(label));
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(vi.mocked(api.putAppConfig).mock.calls[0][0]).toStrictEqual(expected);
  });

  it('does not ask to clear fields that were already empty', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(
      appConfig({
        user_timezone: null,
        default_poll_interval_seconds: undefined,
        browser_preference: undefined,
      }),
    );
    vi.mocked(api.putAppConfig).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<SystemSection />);

    await userEvent.click(await screen.findByRole('button', { name: /^save$/i }));

    expect(vi.mocked(api.putAppConfig).mock.calls[0][0]).toStrictEqual({});
  });

  it('turns auto-install updates on and saves it', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.putAppConfig).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<SystemSection />);

    const toggle = await screen.findByLabelText(/auto-install updates/i);
    expect(toggle).not.toBeChecked();
    await userEvent.click(toggle);
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(vi.mocked(api.putAppConfig).mock.calls[0][0]).toStrictEqual({
      sidecar_auto_update: true,
    });
  });

  it('turns the Claude Code telemetry default on and saves it', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.putAppConfig).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<SystemSection />);

    const toggle = await screen.findByLabelText(/capture claude code side calls/i);
    expect(toggle).not.toBeChecked();
    await userEvent.click(toggle);
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(vi.mocked(api.putAppConfig).mock.calls[0][0]).toMatchObject({
      sidecar_claude_telemetry_default: true,
    });
  });

  it('turns the fleet-wide keep-alive default on and saves it', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.putAppConfig).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<SystemSection />);

    const toggle = await screen.findByLabelText(/keep logins alive on all sidecars/i);
    expect(toggle).not.toBeChecked();
    await userEvent.click(toggle);
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(vi.mocked(api.putAppConfig).mock.calls[0][0]).toMatchObject({
      sidecar_keep_alive_default: true,
    });
  });

  it('shows the keep-alive default as on when the server has it on', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(
      appConfig({ sidecar_keep_alive_default: true }),
    );
    renderWithProviders(<SystemSection />);
    expect(await screen.findByLabelText(/keep logins alive on all sidecars/i)).toBeChecked();
  });

  it('changes the sidecar update channel and includes it in the save', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.putAppConfig).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<SystemSection />);

    await screen.findByLabelText(/timezone/i);
    await userEvent.click(screen.getByRole('combobox'));
    await userEvent.click(await screen.findByRole('option', { name: /edge/i }));

    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(vi.mocked(api.putAppConfig).mock.calls[0][0]).toMatchObject({
      sidecar_update_channel: 'edge',
    });
  });

  it('selects the beta update channel', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.putAppConfig).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<SystemSection />);

    await screen.findByLabelText(/timezone/i);
    await userEvent.click(screen.getByRole('combobox'));
    await userEvent.click(await screen.findByRole('option', { name: /beta/i }));
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    expect(vi.mocked(api.putAppConfig).mock.calls[0][0]).toMatchObject({
      sidecar_update_channel: 'beta',
    });
  });

  it('reflects a loaded edge channel and leaves it alone on save', async () => {
    // Guards the "channel resets on reload" bug: a config loaded as edge must
    // render as edge, and saving without touching it must not send a channel.
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig({ sidecar_update_channel: 'edge' }));
    vi.mocked(api.putAppConfig).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<SystemSection />);

    expect(await screen.findByRole('combobox')).toHaveTextContent(/edge/i);
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));
    expect(vi.mocked(api.putAppConfig).mock.calls[0][0]).toStrictEqual({});
  });

  it('triggers a force collect', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.forceCollect).mockResolvedValue({
      ok: true,
      cards: 3,
      sidecars_triggered: 1,
    });
    renderWithProviders(<SystemSection />);

    await userEvent.click(await screen.findByRole('button', { name: /force collect/i }));
    expect(api.forceCollect).toHaveBeenCalled();
  });

  it('wakes the poller', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.postWake).mockResolvedValue(undefined);
    renderWithProviders(<SystemSection />);

    await userEvent.click(await screen.findByRole('button', { name: /wake poller/i }));
    expect(api.postWake).toHaveBeenCalled();
  });

  it('shows an error, not success, when waking the poller fails', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.postWake).mockRejectedValue(new Error('Too Many Requests'));
    renderWithProviders(<SystemSection />);

    await userEvent.click(await screen.findByRole('button', { name: /wake poller/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Too Many Requests'));
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('keeps unsaved edits when the worktree patterns are saved', async () => {
    vi.mocked(api.fetchAppConfig)
      .mockResolvedValueOnce(appConfig())
      .mockResolvedValue(appConfig({ worktree_patterns: ['*-wt'] }));
    vi.mocked(api.putAppConfig).mockResolvedValue({ status: 'ok' });
    renderWithProviders(<SystemSection />);

    const poll = await screen.findByLabelText(/default poll interval/i);
    await userEvent.clear(poll);
    await userEvent.type(poll, '900');
    await userEvent.type(screen.getByLabelText(/extra worktree directories/i), '*-wt{Enter}');
    await userEvent.click(screen.getByRole('button', { name: /save patterns/i }));

    // The refetched patterns are in once there is nothing left to save.
    await waitFor(() => expect(api.fetchAppConfig).toHaveBeenCalledTimes(2));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /save patterns/i })).toBeDisabled(),
    );
    expect(poll).toHaveValue(900);
  });

  it('runs database cleanup through the dialog', async () => {
    vi.mocked(api.fetchAppConfig).mockResolvedValue(appConfig());
    vi.mocked(api.postCleanup).mockResolvedValue({ ok: true, results: {} });
    renderWithProviders(<SystemSection />);

    await userEvent.click(await screen.findByRole('button', { name: /database cleanup/i }));

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByLabelText(/prune snapshots/i)).not.toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText(/remove sidecars/i), '30');
    await userEvent.click(within(dialog).getByRole('button', { name: /run cleanup/i }));

    expect(api.postCleanup).toHaveBeenCalledWith({
      clear_cache: true,
      remove_inactive_sidecars_days: 30,
    });
  });
});
